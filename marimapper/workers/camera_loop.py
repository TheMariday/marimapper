"""Owns the camera, and drives a scan from start to finish.

Per LED: ask the backend thread to light it, look, ask for it out, see it
go dark, record. A thread: OpenCV releases the GIL while it waits.
"""

import logging
import queue
import math
import time
from queue import Queue
from threading import Event, Thread

import cv2

from marimapper.camera import is_network_stream, shrunk
from marimapper.exposure import DEFAULT_MS as DEFAULT_EXPOSURE_MS
from marimapper.detector import (
    Camera,
    find_led,
    set_cam_dark,
    set_cam_default,
)
from marimapper.led import LED2D
from marimapper.timeout_controller import TimeoutController
from marimapper.workers.backend_loop import BackendGone
from marimapper.events import (
    CameraLost,
    Detected,
    PipelineStopped,
    ScanFailed,
    ScanFinished,
)

logger = logging.getLogger(__name__)

PREVIEW_FPS = 15
PREVIEW_JPEG_QUALITY = 70
# the largest a preview is shown; full-size frames cost the loop ~10%
PREVIEW_MAX_SIZE = (640, 480)


DARKNESS_TIMEOUT_SECONDS = 3.0
# how many times an LED is asked to go out before the scan gives up on it
PUT_OUT_ATTEMPTS = 3

# not None: None means the camera's own default exposure
UNKNOWN = object()
# how far the first LED found may have moved by the end, as a share of the
# picture's width, before the camera is said to have moved; a project sets its own
MOVEMENT_TOLERANCE = 0.01


def let_go(cam) -> None:
    """Put the camera's own settings back and release it, however it ended."""
    try:
        cam.reset()
    except Exception:  # a camera that has gone has nothing to put back
        logger.debug("could not reset the camera", exc_info=True)
    finally:
        cam.device.release()


class StillLit(RuntimeError):
    """An LED asked to go out, again and again, that is still there."""


# the queues the camera thread talks through


class BaseQueue:
    def __init__(self, maxsize: int = 0):
        self._queue = queue.Queue(maxsize)

    def empty(self) -> bool:
        return self._queue.empty()

    def drain(self) -> list:
        """Everything waiting, never blocking: empty() then get() can wait
        for good when another thread takes the last item in between."""
        taken = []
        while True:
            try:
                taken.append(self._queue.get_nowait())
            except queue.Empty:
                return taken


class FrameQueue(BaseQueue):
    """Latest frame wins: the preview only wants the newest."""

    def __init__(self):
        super().__init__(maxsize=1)

    def put(self, frame: bytes) -> None:
        try:
            self._queue.put_nowait(frame)
        except queue.Full:
            pass

    def get(self, timeout=None) -> bytes:
        return self._queue.get(timeout=timeout)


class EventQueue(BaseQueue):
    """What the camera thread says happened, in order: marimapper.events."""

    def put(self, event) -> None:
        self._queue.put(event)

    def get(self, timeout=None):
        return self._queue.get(timeout=timeout)


class CameraLoop(Thread):
    @classmethod
    def open(
        cls,
        device: int | str,
        dark_exposure: float | None,
        threshold: int,
        frame_queue: FrameQueue,
        dark: bool = False,
        resolution: tuple | None = None,
        fourcc: str | None = None,
        focus: int | None = 0,
        gain: int = 0,
        ignore_steady_lights: bool = False,
    ) -> "CameraLoop":
        """Open the camera here, so a missing one raises where it was asked for.

        dark_exposure is in milliseconds. None starts from the camera's own,
        as it was when opened, and the loop's exposure_ms says what that was.
        """
        camera = Camera(device, resolution, fourcc)

        # dark and back: fails now rather than mid-scan, and finds out whether
        # exposure can be set at all. A network stream never can.
        try:
            if dark_exposure is None:
                dark_exposure = camera.own_exposure_ms() or DEFAULT_EXPOSURE_MS
            controls_exposure = set_cam_dark(camera, dark_exposure, focus, gain)
            controls_exposure = controls_exposure and not is_network_stream(device)
            set_cam_default(camera)
        except Exception:
            let_go(camera)
            raise

        loop = cls(
            camera,
            dark_exposure,
            threshold,
            frame_queue,
            dark,
            focus,
            gain,
            ignore_steady_lights,
        )
        loop.controls_exposure = controls_exposure
        return loop

    def __init__(
        self,
        camera: Camera,
        dark_exposure: float,
        threshold: int,
        frame_queue: FrameQueue,
        dark: bool = False,
        focus: int | None = 0,
        gain: int = 0,
        ignore_steady_lights: bool = False,
    ):
        super().__init__()
        self._camera = camera
        self._dark_exposure = dark_exposure
        self._threshold = threshold
        self._frame_queue = frame_queue
        self._dark = dark
        self._focus = focus  # None: autofocus
        self._gain = gain
        # a picture is taken before each LED lights and subtracted, so only
        # new light counts: a window or lamp in view is not taken for an LED
        self._ignore_steady_lights = ignore_steady_lights
        self.controls_exposure = True

        self._output_queues: list[EventQueue] = []
        self._request: Queue = Queue()
        self._settings: Queue = Queue()
        self._exit_event = Event()
        self._stop_scan = Event()
        self.daemon = True

    def add_output_queue(self, output: EventQueue) -> None:
        self._output_queues.append(output)

    def scan(
        self,
        led_ids: list,
        view_id: int,
        check_movement: bool = True,
        backend=None,
        movement_tolerance: float = MOVEMENT_TOLERANCE,
    ) -> None:
        """One sweep of these LEDs, asking backend to light each one."""
        self._stop_scan.clear()
        self._request.put(
            (list(led_ids), view_id, check_movement, backend, movement_tolerance)
        )

    def stop_scan(self) -> None:
        """End the scan once the LED in hand has been dealt with."""
        self._stop_scan.set()

    def set_threshold(self, threshold: int) -> None:
        self._settings.put(("threshold", threshold))

    @property
    def exposure_ms(self) -> float:
        """The scanning exposure, in milliseconds."""
        return self._dark_exposure

    def set_exposure(self, exposure_ms: float) -> None:
        self._settings.put(("exposure", exposure_ms))

    def set_focus(self, focus: int | None) -> None:
        """The scanning picture's focus; None for autofocus."""
        self._settings.put(("focus", focus))

    def set_gain(self, gain: int) -> None:
        self._settings.put(("gain", gain))

    def set_dark(self, on: bool) -> None:
        """Hold the camera at scanning exposure while idle, so the preview matches a scan."""
        self._settings.put(("dark", on))

    def set_ignore_steady_lights(self, on: bool) -> None:
        """Count only light that is new since just before each LED was lit."""
        self._settings.put(("ignore_steady_lights", on))

    def stop(self) -> None:
        self._exit_event.set()

    def emit(self, event) -> None:
        for output in self._output_queues:
            output.put(event)

    def make_display(self):
        """Where annotated frames go, at most PREVIEW_FPS a second."""
        last_sent = 0.0

        def send(image):
            nonlocal last_sent
            now = time.time()
            if now - last_sent < 1 / PREVIEW_FPS:
                return
            last_sent = now
            encoded, buffer = cv2.imencode(
                ".jpg",
                shrunk(image, PREVIEW_MAX_SIZE),
                [cv2.IMWRITE_JPEG_QUALITY, PREVIEW_JPEG_QUALITY],
            )
            if encoded:
                self._frame_queue.put(buffer.tobytes())

        return send

    def read_settings(self) -> None:
        while not self._settings.empty():
            setting, value = self._settings.get()
            if setting == "threshold":
                self._threshold = value
            elif setting == "exposure":
                self._dark_exposure = value
            elif setting == "dark":
                self._dark = value
            elif setting == "focus":
                self._focus = value
            elif setting == "gain":
                self._gain = value
            elif setting == "ignore_steady_lights":
                self._ignore_steady_lights = value

    def dark_settings(self) -> tuple:
        """(exposure, focus, gain): what set_cam_dark is given."""
        return self._dark_exposure, self._focus, self._gain

    def wanted_exposure(self):
        """The dark settings to hold while idle; None for the camera's default."""
        return self.dark_settings() if self._dark else None

    def run(self):
        display = self.make_display()
        cam = self._camera
        timeout_controller = TimeoutController()

        applied = UNKNOWN

        try:
            while not self._exit_event.is_set():
                if not self._request.empty():
                    led_ids, view_id, check_movement, backend, tolerance = (
                        self._request.get()
                    )
                    self.run_scan(
                        cam,
                        display,
                        timeout_controller,
                        led_ids,
                        view_id,
                        check_movement,
                        backend,
                        tolerance,
                    )
                    # a scan sets dark and back, so whatever was held has gone
                    applied = UNKNOWN
                else:
                    wanted = self.wanted_exposure()
                    if wanted != applied:
                        if wanted is None:
                            set_cam_default(cam)
                        else:
                            set_cam_dark(cam, *wanted)
                        applied = wanted

                    if wanted is None:
                        # light: marking what the threshold picks up means nothing in a lit room
                        display(cam.read())
                    else:
                        find_led(cam, self._threshold, display)
                    time.sleep(1 / 60)

                    self.read_settings()
        except Exception as failure:  # unplugged, or a stream that stopped
            logger.error("the camera stopped answering: %s", failure)
            self.emit(CameraLost(str(failure) or type(failure).__name__))
        finally:
            logger.info("camera closing, resetting")
            let_go(cam)

    def run_scan(
        self,
        cam,
        display,
        timeout_controller,
        led_ids,
        view_id,
        check_movement=True,
        backend=None,
        movement_tolerance=MOVEMENT_TOLERANCE,
    ):
        """One sweep, start to finish, then how it ended."""
        set_cam_dark(cam, *self.dark_settings())  # and eats the frames before it

        leds: list = []
        checked = False  # whether the movement check ran to the end
        moved_by = None  # how far the first LED found had moved; None if lost
        answering = True  # whether the backend can still be asked anything

        try:
            backend.go_dark()

            # the strip is out, so a lit pixel now is not an LED
            if find_led(cam, self._threshold, display) is not None:
                if not self._ignore_steady_lights:
                    logger.error("an LED is visible when none should be")
                    self.emit(ScanFailed())
                    return
                # only new light counts, so it is left out of every look
                logger.warning(
                    "something bright is in view with every LED out; it is "
                    "ignored, as only light new since each LED was lit counts"
                )

            for led_id in led_ids:
                # before lighting, so a stop pressed early lights nothing
                if self._stop_scan.is_set():
                    break

                point = self.light_and_look(
                    cam, display, timeout_controller, backend, led_id
                )
                if point is not None:
                    leds.append(LED2D(led_id, view_id, point.u, point.v))
                    self.emit(
                        Detected(
                            led_id,
                            found=True,
                            view_id=view_id,
                            point=(point.u, point.v),
                        )
                    )
                else:
                    self.emit(Detected(led_id, found=False))

            # the first LED found, not the first asked for: that one may be
            # out of sight, and then there would be nothing to compare
            if check_movement and leds and not self._stop_scan.is_set():
                first = leds[0]
                point = self.light_and_look(
                    cam, display, timeout_controller, backend, first.led_id
                )
                moved_by = self.moved_by(point, first)
                checked = True

        except BackendGone as gone:
            answering = False
            logger.error("the LED backend stopped answering mid-scan: %s", gone)
            self.emit(
                PipelineStopped(f"The LED backend stopped answering mid-scan: {gone}.")
            )
            return

        except StillLit as lit:
            logger.error(str(lit))
            self.emit(ScanFailed(str(lit)))
            return

        finally:
            if answering:
                try:
                    backend.go_dark()
                except BackendGone:
                    pass
            try:
                set_cam_default(cam)
            except Exception:  # a camera that has gone; run() says so
                pass

        # an LED that can no longer be found is the biggest knock of all: it
        # may have left the picture, so it is asked about rather than kept
        moved = checked and (moved_by is None or moved_by > movement_tolerance)
        if moved and moved_by is not None:
            logger.error(
                f"the camera moved {moved_by:.1%} of the frame's width, more "
                f"than the {movement_tolerance:.1%} allowed"
            )

        if not leds:
            self.emit(ScanFinished(view_id, kept=False))
        elif moved:
            self.emit(ScanFinished(view_id, kept=True, moved=True, moved_by=moved_by))
        elif self._stop_scan.is_set():
            self.emit(ScanFinished(view_id, kept=True, stopped=True))
        else:
            self.emit(ScanFinished(view_id, kept=True))

    def look(self, cam, display, timeout_controller, reference=None):
        start = time.time()
        deadline = start + timeout_controller.timeout

        while time.time() < deadline:
            point = find_led(cam, self._threshold, display, reference)
            if point is not None:
                timeout_controller.add_response_time(time.time() - start)
                return point

        return None

    def light_and_look(self, cam, display, timeout_controller, backend, led_id):
        """Light one LED, look for it, and see it out before anything else."""
        # taken again for every LED, so daylight drifting and the camera's
        # own adjustments don't build up over a long scan
        reference = cam.read() if self._ignore_steady_lights else None
        backend.light(led_id)
        point = self.look(cam, display, timeout_controller, reference)
        self.put_out(cam, display, backend, led_id, reference)
        return point

    def put_out(self, cam, display, backend, led_id: int, reference=None) -> None:
        """Ask for the LED out until it is: a lost "off" would otherwise be
        found as the next LED. Raises StillLit if it never goes."""
        for _ in range(PUT_OUT_ATTEMPTS):
            backend.put_out(led_id)
            if self.wait_for_darkness(cam, display, reference):
                return
            logger.warning(f"LED {led_id} is still visible after being turned off")

        raise StillLit(
            f"LED {led_id} was still lit after being turned off "
            f"{PUT_OUT_ATTEMPTS} times, so the scan stopped. Check the "
            "controller, and that nothing else bright is in view."
        )

    def wait_for_darkness(self, cam, display, reference=None) -> bool:
        deadline = time.time() + DARKNESS_TIMEOUT_SECONDS

        while time.time() < deadline:
            if find_led(cam, self._threshold, display, reference) is None:
                return True

        return False

    def moved_by(self, point, first: LED2D):
        """How far the first LED found, seen again at point, has moved since,
        as a share of the picture's width. None when it wasn't seen again."""
        if point is None:
            logger.warning(
                f"went back to check led {first.led_id} for movement and could no "
                "longer find it, so the scan is treated as moved"
            )
            return None

        return math.hypot(point.u - first.u, point.v - first.v)
