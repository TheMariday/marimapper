"""The Configure dialogue: looking through the camera at what a scan sees.

It opens dark, as a scan looks. Done records that someone looked; Cancel
puts back what it was opened with. It belongs to the browser it opened in.
"""

import sys
from typing import Optional

import viser

from marimapper.ui.commands import from_a_person
from marimapper.ui.custom_ui_elements import PerBrowser, set_prop
from marimapper.events import PipelineError
from marimapper.ui.state import MMState

PREVIEW_SIZE = (480, 640, 3)

# OpenCV can't ask a camera its ranges: these suit most UVC webcams
FOCUS_RANGE = (0, 255)
GAIN_RANGE = (0, 255)


WINDOWS_EXPOSURE_NOTE = (
    "Exposure is usually powers of two in seconds, usually -13 to -1: "
    "-6 is 1/64 s, -10 about 1/1000 s"
)
LINUX_EXPOSURE_NOTE = (
    "Exposure is usually tenths of a millisecond, usually 3 to 2000 or so: 100 is 10 ms"
)
# anywhere else, both: which one applies isn't known
EXPOSURE_NOTE = f"- {WINDOWS_EXPOSURE_NOTE}\n- {LINUX_EXPOSURE_NOTE}"


MAC_EXPOSURE_NOTE = (
    "Exposure can't be set from here on macOS. "
    "Darken the picture in the camera's own settings or app, "
    "or dim the room, until only the LED shows, then set the threshold below."
)


def exposure_settable(platform: Optional[str] = None) -> bool:
    """Whether this OS lets OpenCV set a camera's exposure: macOS doesn't
    (https://github.com/TheMariday/marimapper/issues/51)."""
    return (platform or sys.platform) != "darwin"


def exposure_note(platform: Optional[str] = None) -> str:
    """The units for the machine marimapper runs on, which is the camera's:
    not the browser's, which may be another machine."""
    platform = platform or sys.platform
    if platform == "win32":
        return WINDOWS_EXPOSURE_NOTE
    if platform.startswith("linux"):
        return LINUX_EXPOSURE_NOTE
    if platform == "darwin":
        return MAC_EXPOSURE_NOTE
    return EXPOSURE_NOTE


# OpenCV can't ask a camera its ranges, so this says what's usual
FOCUS_AND_GAIN_NOTE = "Most webcams take 0 to 255 for both, often in steps of 5."

NO_EXPOSURE_NOTE = (
    "This camera doesn't let its exposure be set from here. "
    "Darken the picture in the camera's own settings or app, "
    "or dim the room, until only the LED "
    "shows, then set the threshold below."
)


def parse_exposure(text: str) -> Optional[int]:
    """The whole number typed, or None while it isn't one yet."""
    try:
        return int(text.strip())
    except ValueError:
        return None


def exposure_text(value: int) -> str:
    return str(int(value))


def placeholder():
    import numpy as np

    return np.full(PREVIEW_SIZE, 16, dtype=np.uint8)


class Configure:
    """The dialogue, while it is open. One at a time, for one browser."""

    def __init__(self, app):
        self._app = app
        self._shown = PerBrowser(limit=1)  # one browser at a time
        self._preview = None
        # what Cancel puts back: the camera's settings, and the test LED
        self._before = None
        self._focus = None  # the slider, greyed out while autofocus is on

    def start(self, client) -> bool:
        """Open it dark, with an LED blinking. True if it went up."""
        state = self._app.state
        reason = state.why_not_configure()
        if reason:
            raise PipelineError(reason)
        if not self.open(client, state):
            return False

        camera = state.camera
        self._before = (
            camera.exposure,
            camera.threshold,
            camera.autofocus,
            camera.focus,
            camera.gain,
            state.test_led,
        )

        self._app.cameras.set_dark(True)
        self._app.led_backend.set_test_led(True)
        state.ask_for_redraw()
        return True

    def stop(self) -> bool:
        """Take it down and put the camera back, recording nothing. True if it was up."""
        if not self.is_open():
            return False

        self.close()
        self._app.cameras.set_dark(False)
        self._app.led_backend.set_test_led(False)
        self._app.state.ask_for_redraw()
        return True

    def done(self) -> None:
        """Close it, recording that someone looked: the only thing that sets prepared."""
        if self.stop():
            self._app.cameras.change(prepared=True)

    def cancel(self) -> None:
        """Close it and put back what it was opened with."""
        if not self.stop():
            return

        exposure, threshold, autofocus, focus, gain, test_led = self._before
        # after closing, so these do not take the camera dark again
        cameras = self._app.cameras
        cameras.set_exposure(exposure)
        cameras.set_threshold(threshold)
        cameras.set_focus(autofocus, focus)
        cameras.set_gain(gain)
        self._app.state.test_led = test_led

    def set_led(self, led_id: int) -> None:
        self._app.state.test_led = led_id
        if self.is_open():
            self._app.led_backend.set_test_led(True)

    def set_exposure(self, exposure: int) -> None:
        """Saved, and seen at once while the dialogue is open."""
        self._app.cameras.set_exposure(exposure)
        if self.is_open():
            self._app.cameras.set_dark(True)

    def set_threshold(self, threshold: int) -> None:
        self._app.cameras.set_threshold(threshold)

    def set_autofocus(self, on: bool) -> None:
        self._app.cameras.set_focus(on, self._app.state.camera.focus)
        self.show_dark()

    def set_focus(self, focus: int) -> None:
        self._app.cameras.set_focus(self._app.state.camera.autofocus, focus)
        self.show_dark()

    def set_gain(self, gain: int) -> None:
        self._app.cameras.set_gain(gain)
        self.show_dark()

    def show_dark(self) -> None:
        """Seen at once while the dialogue is open."""
        if self.is_open():
            self._app.cameras.set_dark(True)

    def open(self, client, state: MMState) -> bool:
        """Build it in the browser that asked. True if it went up."""
        return self._shown.show(client, lambda client: self.build(client, state))

    def build(self, client, state: MMState):
        with client.gui.add_modal("Configure") as modal:
            self._preview = client.gui.add_image(placeholder(), label="Camera")

            self.add_led(client, state)
            self.add_exposure(client, state)
            self.add_threshold(client, state)
            self.add_focus_and_gain(client, state)

            done = client.gui.add_button("Done", icon=viser.Icon.CHECK)
            done.on_click(lambda _: self._app.commands.later(self.done))

            cancel = client.gui.add_button("Cancel", icon=viser.Icon.X)
            cancel.on_click(lambda _: self._app.commands.later(self.cancel))

        return modal

    def add_led(self, client, state: MMState) -> None:
        led = client.gui.add_number(
            "LED",
            state.test_led,
            min=0,
            step=1,
            hint="Which LED to blink while you aim and tune. It blinks rather "
            "than sitting there: in a dark frame a steady dot and a "
            "reflection look alike, and one of them goes away.",
        )

        @led.on_update
        @from_a_person
        def _(event):
            self._app.commands.later(self.set_led, int(event.target.value))

    def add_exposure(self, client, state: MMState) -> None:
        if not exposure_settable():
            client.gui.add_markdown(MAC_EXPOSURE_NOTE)
            return

        if not state.camera_controls_exposure:
            client.gui.add_markdown(NO_EXPOSURE_NOTE)
            return

        client.gui.add_markdown(exposure_note())
        exposure = client.gui.add_text(
            "Exposure",
            exposure_text(state.camera.exposure),
            hint="How dark the camera goes while scanning. Lower is darker.",
        )

        @exposure.on_update
        @from_a_person
        def _(event):
            value = parse_exposure(event.target.value)
            if value is not None:
                self._app.commands.later(self.set_exposure, value)

    def add_threshold(self, client, state: MMState) -> None:
        threshold = client.gui.add_slider(
            "Threshold",
            0,
            255,
            1,
            state.camera.threshold,
            hint="How bright a pixel must be to count as an LED. Raise it if "
            "the picture finds things that aren't LEDs.",
        )

        @threshold.on_update
        @from_a_person
        def _(event):
            self._app.commands.later(self.set_threshold, int(event.target.value))

    def add_focus_and_gain(self, client, state: MMState) -> None:
        """Folded away: the defaults suit most webcams. Not for a stream."""
        if not state.camera_controls_exposure:
            self._focus = None
            return

        camera = state.camera
        with client.gui.add_folder("Focus and gain", expand_by_default=False):
            client.gui.add_markdown(FOCUS_AND_GAIN_NOTE)
            autofocus = client.gui.add_checkbox(
                "Autofocus",
                camera.autofocus,
                hint="Off, focus stays where Focus puts it for the whole scan. "
                "On, the camera may hunt between LEDs in the dark.",
            )
            focus = client.gui.add_slider(
                "Focus",
                *FOCUS_RANGE,
                1,
                int(camera.focus),
                disabled=camera.autofocus,
                hint="Where focus is held. 0 is far on most webcams; raise it "
                "for LEDs close to the camera. Some cameras ignore it.",
            )
            gain = client.gui.add_slider(
                "Gain",
                *GAIN_RANGE,
                1,
                int(camera.gain),
                hint="Brightens the picture, and its noise with it. Leave it at "
                "0 unless the LEDs are too dim to pick out at any exposure.",
            )
        self._focus = focus

        @autofocus.on_update
        @from_a_person
        def _(event):
            self._app.commands.later(self.set_autofocus, bool(event.target.value))

        @focus.on_update
        @from_a_person
        def _(event):
            self._app.commands.later(self.set_focus, int(event.target.value))

        @gain.on_update
        @from_a_person
        def _(event):
            self._app.commands.later(self.set_gain, int(event.target.value))

    def belongs_to(self, client) -> bool:
        return self._shown.shown_in(client)

    def close(self) -> None:
        self._shown.close_all()
        self._preview = None
        self._focus = None

    def is_open(self) -> bool:
        return self._shown.any()

    def render(self, state: MMState) -> None:
        """Write the state out to the dialogue's widgets, as the sidebar's
        render does: Focus greys out while the camera focuses itself."""
        if self._focus is not None:
            set_prop(self._focus, "disabled", state.camera.autofocus)

    def show_frame(self, image) -> None:
        if self._preview is not None:
            self._preview.image = image
