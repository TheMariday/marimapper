"""The seam between the UI and the capture threads.

The UI calls in here and learns what happened from poll(). The slow calls
-- opening a camera, connecting, uploading -- run as background jobs.
"""

import logging
from functools import partial
from typing import Optional

from marimapper.database_populator import DEFAULT_CAMERA_MODEL
from marimapper.processes.backend_loop import BackendGone, BackendLoop, backend_close
from marimapper.processes.camera_loop import MOVEMENT_TOLERANCE, CameraLoop
from marimapper.processes.queues import Queue2D, FrameQueue, DetectionControlEnum
from marimapper.processes.sfm_process import SFM
from marimapper.ui.reconstructor import Reconstructor

from marimapper.ui.pipeline_events import (
    CameraLost,
    CameraSpec,
    Detected,
    Event,
    Frame,
    PipelineError,
    PipelineStopped,
    ScanFailed,
    ScanFinished,
)

STOP_TIMEOUT_SECONDS = 10


logger = logging.getLogger(__name__)


def translate(control: DetectionControlEnum, data) -> Event:
    """What one message from the camera loop means, as an event."""
    if control == DetectionControlEnum.DETECT:
        return Detected(
            data.led_id,
            found=True,
            view_id=data.view_id,
            point=(float(data.point.u()), float(data.point.v())),
        )
    if control == DetectionControlEnum.SKIP:
        return Detected(data, found=False)
    if control == DetectionControlEnum.DONE:
        return ScanFinished(data, kept=True)
    if control == DetectionControlEnum.STOPPED:
        return ScanFinished(data, kept=True, stopped=True)
    if control == DetectionControlEnum.MOVED:
        return ScanFinished(data.view_id, kept=True, moved=True, moved_by=data.distance)
    if control == DetectionControlEnum.DELETE:
        return ScanFinished(data, kept=False)
    if control == DetectionControlEnum.LOST:
        return CameraLost(data)
    if control == DetectionControlEnum.UNANSWERED:
        return PipelineStopped(f"The LED backend stopped answering mid-scan: {data}.")
    if control == DetectionControlEnum.FAIL:
        # data: why, when it isn't the check before the scan
        return ScanFailed(
            data
            or "An LED was visible before the scan started. Turn the LEDs off, "
            "or raise the detection threshold."
        )
    raise ValueError(f"the camera loop said something new: {control}")


class Pipeline:
    """Owns the capture threads and the solver, and reports what they do.

    camera_loop, backend_loop and solver can be stand-ins, for tests.
    """

    def __init__(
        self,
        camera_model: str = DEFAULT_CAMERA_MODEL,
        camera_loop=CameraLoop,
        backend_loop=BackendLoop,
        solver=SFM,
    ):
        self._camera_loop = camera_loop
        self._backend_loop = backend_loop
        self._backend: Optional[BackendLoop] = None
        self._camera: Optional[CameraLoop] = None
        self._device: Optional[int | str] = None
        self._frames: Optional[FrameQueue] = None
        self._check_movement = True
        self._movement_tolerance = MOVEMENT_TOLERANCE
        # a job is starting or stopping the backend: not alive is not a failure
        # then. The backend's alone: the camera opens in a lane of its own, and
        # one flag for both let either job's end clear it mid-way through the
        # other, and hid every event for the minute a webcam can take to open
        self._backend_changing = False
        self._updates = Queue2D()
        self._led_count = 0

        # outlives connecting: a loaded project shows its map with no hardware
        self._reconstructor = Reconstructor(camera_model, solver=solver)

    def connected(self) -> bool:
        """The LED backend is up."""
        return self._backend is not None and self._backend.is_alive()

    def camera_alive(self) -> bool:
        """The camera that was opened is still up; True when none was."""
        return self._camera is None or self._camera.is_alive()

    def running(self) -> bool:
        return self.connected() and self._camera is not None and self.camera_alive()

    def live_device(self) -> Optional[int | str]:
        if self._camera is not None and self._camera.is_alive():
            return self._device
        return None

    def reconstructing(self) -> bool:
        """Whether a map that is still wanted is on its way."""
        return self._reconstructor.reconstructing()

    def forget_reconstruction(self) -> None:
        self._reconstructor.forget()

    def led_count(self) -> int:
        return self._led_count

    def open_camera(self, spec: Optional[CameraSpec]) -> None:
        """Open the camera for this spec, or close it for None. Raises why it can't."""
        self.stop_camera()

        if spec is None:
            return

        frames = FrameQueue()
        try:
            camera = self._camera_loop.open(
                device=spec.device,
                dark_exposure=spec.exposure,
                threshold=spec.threshold,
                frame_queue=frames,
                dark=spec.dark,
                resolution=spec.resolution,
                fourcc=spec.fourcc,
                focus=spec.focus,
                gain=spec.gain,
            )
        except Exception as failure:
            logger.warning("could not open camera %s: %s", spec.device, failure)
            raise PipelineError(
                f"Could not open camera {spec.device}: {failure}"
            ) from failure

        camera.add_output_queue(self._updates)
        camera.start()

        # published together: poll() runs meanwhile and must not see half
        self._device, self._camera, self._frames = spec.device, camera, frames

    def start(
        self,
        backend_factory: partial,
        check_movement: bool = True,
    ) -> int:
        """Open the LED backend, leaving the camera be. Returns its LED count."""
        self._backend_changing = True
        try:
            return self.start_backend(backend_factory, check_movement)
        finally:
            self._backend_changing = False

    def start_backend(self, backend_factory, check_movement) -> int:
        self.stop_backend()

        self._check_movement = check_movement

        driver = None
        try:
            driver = backend_factory()
            self._led_count = driver.get_led_count()
        except Exception as failure:
            # it may hold a port or a thread already, and nothing else will close it
            if driver is not None:
                backend_close(driver)
            raise PipelineError(
                f"Could not open the LED backend: {failure}"
            ) from failure

        # started before it is published, so poll() never sees it not alive yet
        loop = self._backend_loop(driver)
        loop.start()
        self._backend = loop

        return self._led_count

    def stop_backend(self) -> None:
        if self._backend is not None:
            changing, self._backend_changing = self._backend_changing, True
            try:
                self._backend.stop()
                self._backend.join(timeout=STOP_TIMEOUT_SECONDS)
                self._backend = None
            finally:
                self._backend_changing = changing

    def stop_camera(self) -> None:
        """Close the camera and drop its unread detections, which belong to no view now."""
        if self._camera is not None:
            self._camera.stop()
            self._camera.join(timeout=STOP_TIMEOUT_SECONDS)

        # never waits: poll() may be emptying it at the same moment
        self._updates.drain()

        self._camera = None
        self._device = None
        self._frames = None

    def stop(self) -> None:
        """Tell everything to stop, then wait: stopped together, they go together."""
        for process in [p for p in [self._backend, self._camera] if p]:
            process.stop()

        self.stop_backend()
        self.stop_camera()

    def let_go_of_backend(self) -> None:
        """Drop a backend that stopped answering without joining it: it may never return."""
        if self._backend is not None:
            self._backend.stop()
            self._backend = None

    def close(self) -> None:
        self.stop()
        self._reconstructor.close()

    def reconstruct(self, request, camera_model: Optional[str] = None) -> None:
        self._reconstructor.reconstruct(request, camera_model)

    def start_scan(
        self,
        led_ids: list,
        view_id: int,
        check_movement: Optional[bool] = None,
        movement_tolerance: Optional[float] = None,
    ) -> None:
        """One sweep of these LEDs, recorded as view_id. Movement settings not
        given are as the last scan had them."""
        if check_movement is not None:
            self._check_movement = check_movement
        if movement_tolerance is not None:
            self._movement_tolerance = movement_tolerance
        if not self.connected():
            raise PipelineError("The pipeline is not running")
        if self._camera is None:
            raise PipelineError("No camera. Add one under Camera to scan with it.")
        if not self.running():
            raise PipelineError("The camera stopped; reconnect before scanning")
        if not led_ids:
            raise PipelineError("No LEDs to scan")

        self._camera.scan(
            led_ids,
            view_id,
            self._check_movement,
            self._backend,
            self._movement_tolerance,
        )

    def abort_scan(self) -> None:
        if self._camera is not None:
            self._camera.stop_scan()

    def can_upload_map(self) -> bool:
        return self.connected() and self._backend.offers("upload_map")

    def upload_map(self, positions: dict) -> None:
        """Send a map and wait for the controller to take it. Run as a job."""
        if not self.can_upload_map():
            raise PipelineError("The connected backend can't take a map")
        try:
            self._backend.upload_map(positions)
        except BackendGone as refused:
            raise PipelineError(str(refused)) from refused

    def set_test_led(self, led_id: int, on: bool) -> None:
        if self.connected():
            self._backend.set_test_led(led_id, on)

    def set_threshold(self, threshold: int) -> None:
        if self._camera is not None:
            self._camera.set_threshold(threshold)

    def camera_controls_exposure(self) -> bool:
        """True with no camera open: there is nothing to say it can't."""
        return getattr(self._camera, "controls_exposure", True)

    def set_exposure(self, exposure: int) -> None:
        if self._camera is not None:
            self._camera.set_exposure(exposure)

    def set_focus(self, focus) -> None:
        if self._camera is not None:
            self._camera.set_focus(focus)

    def set_gain(self, gain: int) -> None:
        if self._camera is not None:
            self._camera.set_gain(gain)

    def set_dark(self, on: bool) -> None:
        """Hold the camera at scanning exposure while idle, so the preview matches."""
        if self._camera is not None:
            self._camera.set_dark(on)

    def poll(self) -> list:
        """Everything that has happened since the last call. Never blocks."""
        events: list = []

        # a dead backend is the backend falling over, and only that: the
        # camera stays open, as it does when one stops answering mid-scan
        backend = self._backend
        if (
            not self._backend_changing
            and backend is not None
            and not backend.is_alive()
        ):
            self.let_go_of_backend()
            events.append(PipelineStopped("The LED backend stopped unexpectedly"))

        # held once: a camera job may swap or drop the queue meanwhile
        frames = self._frames
        if frames is not None:
            events.extend(Frame(jpeg) for jpeg in frames.drain())

        events.extend(self._reconstructor.poll())

        for update in self._updates.drain():
            event = translate(*update)
            if isinstance(event, PipelineStopped):
                if any(isinstance(said, PipelineStopped) for said in events):
                    continue  # the scan finding it gone is the same news
                self.let_go_of_backend()
            events.append(event)

        return events
