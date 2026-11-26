"""The camera's lifecycle as the UI sees it: choosing, connecting, settings.

Like the LED backend: choosing picks a camera and shows its settings, and
Connect opens it. open() is the slow part, run as a job; everything else runs
on the loop.
"""

from dataclasses import replace

from marimapper.ui.pipeline_events import CameraLost, CameraSpec, PipelineError
from marimapper.ui.state import CameraConfig


class Cameras:

    def __init__(self, app):
        self._app = app
        self._state = app.state

    @property
    def _pipeline(self):
        """Asked each time: tests swap it for a fake."""
        return self._app.pipeline

    def live(self) -> bool:
        return self._pipeline.live_device() is not None

    @staticmethod
    def spec(camera: CameraConfig, dark: bool = False) -> CameraSpec:
        resolution, fourcc = camera.capture()
        return CameraSpec(
            device=camera.opens(),
            exposure=int(camera.exposure),
            threshold=int(camera.threshold),
            dark=dark,
            resolution=resolution,
            fourcc=fourcc,
        )

    def wanted(self):
        """The device that should be open, or None."""
        if not self._state.camera_connected:
            return None
        return self._state.camera.opens()

    def refresh_needed(self) -> bool:
        """Whether what is open has drifted from what was asked for."""
        if self._state.scanning:
            return False

        return self.wanted() != self._pipeline.live_device()

    def open(self, spec) -> None:
        """Open the camera for this spec, or none. Slow, and touches no state."""
        self._pipeline.open_camera(spec)

    def refresh(self) -> None:
        if not self.refresh_needed():
            return

        camera = self._state.camera if self.wanted() is not None else None
        spec = self.spec(camera, self._state.camera_dark) if camera else None
        self._state.camera_opening = camera is not None

        self._app.jobs.start(
            "Opening the camera" if camera else "Closing the camera",
            lambda: self.open(spec),
            lambda _result, error: self._refreshed(error),
        )

    def _refreshed(self, error) -> None:
        self._state.camera_opening = False
        self._state.camera_controls_exposure = self._pipeline.camera_controls_exposure()
        # whether it opened is not in the state, so nothing else asks for a redraw
        self._app.redraw()

        if error is not None:
            # still chosen, with its settings: Connect tries again
            self._state.camera_connected = False
            raise error

    def choose(self, source: str, value=None) -> None:
        """Pick a camera and show its settings; Connect opens it."""
        self._state.camera = self._state.camera.chose(source, value)
        self.disconnect()

    def connect(self) -> None:
        if self._state.camera.opens() is None:
            raise PipelineError("Choose a camera before connecting")
        self._state.camera_connected = True
        self.refresh()

    def disconnect(self) -> None:
        self._state.camera_connected = False
        self.refresh()

    def lost(self, event: CameraLost) -> None:
        self._app.hardware_lost()
        self._state.camera_connected = False
        self._app.notify_all(
            f"The camera stopped answering ({event.message}). Connect it "
            "again once it is back.",
            error=True,
        )

    def change(self, **changes) -> None:
        """Change how the camera sees. Which camera it is goes through choose()."""
        self._state.camera = replace(self._state.camera, **changes)

    def set_exposure(self, exposure: int) -> None:
        """Saved, and handed to the open camera without reopening it."""
        self.change(exposure=exposure)
        self._pipeline.set_exposure(exposure)

    def set_threshold(self, threshold: int) -> None:
        """Saved, and handed to the open camera without reopening it."""
        self.change(threshold=threshold)
        self._pipeline.set_threshold(threshold)

    def set_dark(self, on: bool) -> None:
        self._state.camera_dark = on
        self._pipeline.set_dark(on)

    def watch(self, watcher) -> None:
        """Take what the watcher last heard is plugged in; not asked mid-scan."""
        watcher.paused = self._state.scanning
        if watcher.cameras != self._state.available_cameras:
            self._state.available_cameras = watcher.cameras

    def take_saved(self) -> None:
        """The project's camera, chosen but not open: webcam numbers shift, so
        Connect is pressed by someone who can see which one it is."""
        self._state.camera_connected = False
        self._state.camera_dark = False
