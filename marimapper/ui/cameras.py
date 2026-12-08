"""The camera's lifecycle as the UI sees it: choosing, connecting, settings.

Like the LED backend: choosing picks a camera and shows its settings, and
Connect opens it. open() is the slow part, run as a job; everything else runs
on the loop.
"""

import time
from dataclasses import replace

from marimapper.ui import jobs
from marimapper.events import CameraLost, CameraSpec, PipelineError
from marimapper.ui.state import NO_CAMERA, CameraConfig

# from Connect to the first picture; a webcam's open can block with no end
OPEN_TIMEOUT_SECONDS = 30.0


class Cameras:
    def __init__(self, app):
        self._app = app
        self._state = app.state
        # when Connect was pressed, while waiting for the first picture
        self._opening_since = None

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
            exposure_ms=camera.exposure_ms,
            threshold=int(camera.threshold),
            dark=dark,
            resolution=resolution,
            fourcc=fourcc,
            focus=camera.dark_focus(),
            gain=int(camera.gain),
            ignore_steady_lights=bool(camera.ignore_steady_lights),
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
        opening = camera is not None
        self._state.camera_opening = opening
        self._opening_since = time.time() if opening else None

        self._app.jobs.start(
            jobs.OPENING_CAMERA if camera else jobs.CLOSING_CAMERA,
            lambda: self.open(spec),
            lambda _result, error: self._refreshed(error),
        )

    def _refreshed(self, error) -> None:
        """Opened (still waiting for a picture) or closed, or why it couldn't."""
        self._state.camera_controls_exposure = self._pipeline.camera_controls_exposure()
        if error is None and self._state.camera.exposure_ms is None:
            # none chosen yet: start from what the camera itself was using
            own = self._pipeline.camera_exposure_ms()
            if own is not None:
                self.change(exposure_ms=own)
        # whether it opened is not in the state, so nothing else asks for a redraw
        self._app.redraw()

        if error is not None:
            # still chosen, with its settings: Connect tries again
            self.stop_waiting()
            self._state.camera_connected = False
            raise error

        if not self.live():
            self.stop_waiting()
        # given up on, or chosen again, while it was opening
        self.refresh()

    def stop_waiting(self) -> None:
        self._state.camera_opening = False
        self._opening_since = None

    def saw_a_picture(self) -> None:
        """The first picture is what makes it connected, not the open returning."""
        if self._state.camera_opening and self.live():
            self.stop_waiting()

    def check_opening(self, now: float) -> None:
        """Give up on a camera that hasn't sent a picture in time."""
        if (
            self._opening_since is None
            or now - self._opening_since < OPEN_TIMEOUT_SECONDS
        ):
            return

        device = self._state.camera.opens()
        self.stop_waiting()
        self._state.camera_connected = False
        self._app.say(
            f"Camera {device} didn't send a picture within "
            f"{OPEN_TIMEOUT_SECONDS:g} seconds. Check that it is plugged in and "
            "that nothing else is using it.",
            error=True,
        )
        # an open still under way closes itself when it returns
        if not self._app.jobs.busy(jobs.CAMERA):
            self.refresh()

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
        """Back to Choose your camera: webcam numbers shift as one goes, so the
        number it had may now be a different camera."""
        self._app.hardware_lost(f"the camera stopped answering: {event.message}")
        self.stop_waiting()
        self._state.camera = self._state.camera.chose(NO_CAMERA)
        self._state.camera_connected = False
        self._app.say(
            f"The camera stopped answering ({event.message}). Choose it "
            "again once it is back.",
            error=True,
        )

    def change(self, **changes) -> None:
        """Change how the camera sees. Which camera it is goes through choose()."""
        self._state.camera = replace(self._state.camera, **changes)

    def set_exposure(self, exposure_ms: float) -> None:
        """Saved, and handed to the open camera without reopening it."""
        self.change(exposure_ms=exposure_ms)
        self._pipeline.set_exposure(exposure_ms)

    def set_threshold(self, threshold: int) -> None:
        """Saved, and handed to the open camera without reopening it."""
        self.change(threshold=threshold)
        self._pipeline.set_threshold(threshold)

    def set_focus(self, autofocus: bool, focus: int) -> None:
        """Saved, and handed to the open camera without reopening it."""
        self.change(autofocus=autofocus, focus=focus)
        self._pipeline.set_focus(self._state.camera.dark_focus())

    def set_gain(self, gain: int) -> None:
        """Saved, and handed to the open camera without reopening it."""
        self.change(gain=gain)
        self._pipeline.set_gain(gain)

    def set_ignore_steady_lights(self, on: bool) -> None:
        """Saved, and handed to the open camera without reopening it."""
        self.change(ignore_steady_lights=on)
        self._pipeline.set_ignore_steady_lights(on)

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
        self.stop_waiting()
        self._state.camera_connected = False
        self._state.camera_dark = False
