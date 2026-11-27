"""Which 2D view of the map is chosen: none, or one of its axes.

One choice, under Export: the scene shows that view's shadow, and the 2D map
export writes it. None shows no shadow and leaves nothing to export.
"""

import viser

from marimapper.projection import ALONG_X, ALONG_Y, ALONG_Z
from marimapper.ui.custom_ui_elements import bind, set_value
from marimapper.ui.state import NO_VIEW

AXIS_LABELS = {
    ALONG_X: "X",
    ALONG_Y: "Y",
    ALONG_Z: "Z",
}

# value -> label: none, then the three axes. Fixed: nothing on offer depends
# on the project
CHOICES = {NO_VIEW: "None", **AXIS_LABELS}


def short_label(value: str) -> str:
    """What the 2D map button says it writes: X, Y or Z."""
    return AXIS_LABELS.get(value, "")


def value_for(label: str) -> str:
    for value, shown in CHOICES.items():
        if shown == label:
            return value
    return NO_VIEW


class ViewPicker:
    """A dropdown of the views, written to and from state.flat_view."""

    def __init__(self, gui: viser.GuiApi, state, label: str, hint: str):
        self.dropdown = gui.add_dropdown(
            label,
            tuple(CHOICES.values()),
            initial_value=CHOICES[state.chosen_view()],
            hint=hint,
        )
        bind(self.dropdown, state, "flat_view", value_for)

    def render(self, state) -> None:
        set_value(self.dropdown, CHOICES[state.chosen_view()])
