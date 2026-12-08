"""The Capture tab's Scan control folder: Start/Stop, which LEDs, the strip, movement."""

import viser

from marimapper.ui import custom_ui_elements as viser_custom
from marimapper.ui import movement, ranges
from marimapper.ui.commands import from_a_person
from marimapper.ui.custom_ui_elements import bind, set_value
from marimapper.ui.state import MMState
from marimapper.ui.ui_style import CONNECT, SCAN_ICONS, SCAN_LABELS, draw_toggle


def duration(seconds: float) -> str:
    """45s, 3m 05s, 1h 02m."""
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m {seconds:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m"


def scan_speed(reached: int, total: int, elapsed: float) -> str:
    """Speed and time left, averaged over the whole scan so hidden LEDs don't jolt it."""
    if reached == 0 or elapsed <= 0:
        return "Starting..."
    rate = reached / elapsed
    left = max(0, total - reached) / rate
    return f"**{rate:.1f}** LEDs/s, about **{duration(left)}** left"


class ScanControl:
    def __init__(self, gui: viser.GuiApi, state: MMState):
        with gui.add_folder("Scan control"):
            # Start Scan, then Stop Scan: the same shape as Connect
            self.scan_button = gui.add_button(
                "Start Scan", color=CONNECT, icon=SCAN_ICONS[0], disabled=True
            )

            self.scan_range_text = gui.add_text(
                "LEDs",
                state.scan_range,
                hint="Which LEDs to scan: a range like 0-99, a list like "
                "0,5,10, or a mixture like 0-49,100-149. Both ends are "
                "included.",
            )
            self.scan_range_summary = gui.add_markdown(
                ranges.describe(state.scan_range)
            )

            self.scan_progress = viser_custom.CustomProgress(gui)
            self.scan_speed = gui.add_markdown("", visible=False)

            self.check_movement_dropdown = gui.add_dropdown(
                "Movement tolerance",
                movement.choices(state.movement_tolerance),
                initial_value=movement.label(
                    state.check_movement, state.movement_tolerance
                ),
                hint="Light the first LED found again at the end, and ask "
                "before saving if it has moved more than this share of the "
                "picture's width. Loosen it if a camera that stayed put is "
                "said to have moved; turn it off for a rig meant to move.",
            )

            self.scan_sound_checkbox = gui.add_checkbox(
                "Sound when done",
                state.scan_sound,
                hint="Play a sound on this computer when a scan ends: rising if "
                "it found LEDs, low if it found none or was cut short. Not when "
                "you stop it yourself.",
            )

        @self.check_movement_dropdown.on_update
        @from_a_person
        def _(event):
            tolerance = movement.tolerance_from(
                self.check_movement_dropdown.value, state.movement_tolerance
            )
            state.check_movement = tolerance is not None
            if tolerance is not None:
                state.movement_tolerance = tolerance

        bind(self.scan_range_text, state, "scan_range")
        bind(self.scan_sound_checkbox, state, "scan_sound")

    def render(self, state: MMState, capture=None):
        """capture is the scan in flight, which the strip and speed line show."""
        set_value(self.scan_range_text, state.scan_range)
        self.scan_range_summary.content = ranges.describe(state.scan_range)
        # greyed out with Start Scan, unless the range itself is what's wrong
        self.scan_range_text.disabled = bool(state.why_not_ready_to_scan())

        # a scan in flight owns the strip; after, it is grey again
        if capture is not None:
            self.scan_progress.sweep(
                capture.led_ids, capture.results(), lit=capture.lit()
            )
        else:
            self.scan_progress.show(ranges.selection(state.scan_range))

        self.scan_speed.visible = state.scanning
        if capture is not None:
            self.scan_speed.content = scan_speed(*capture.progress())

        offered = movement.choices(state.movement_tolerance)
        if tuple(self.check_movement_dropdown.options) != offered:
            self.check_movement_dropdown.options = offered
        set_value(
            self.check_movement_dropdown,
            movement.label(state.check_movement, state.movement_tolerance),
        )
        # read once, as a scan starts: changing it mid-scan would do nothing
        self.check_movement_dropdown.disabled = state.scanning

        # starting until the first LED has been looked at
        starting = state.scanning and capture is not None and not capture.reached
        draw_toggle(
            self.scan_button,
            on=state.scanning and not starting,
            busy=starting or state.scan_stopping,
            ready=not state.why_not_scan(),
            labels=SCAN_LABELS,
            icons=SCAN_ICONS,
        )
