"""The Reconstruction tab: when to rebuild, what it made, how gaps are filled, which way up."""

import viser

from marimapper.database_populator import CAMERA_MODELS, DEFAULT_CAMERA_MODEL
from marimapper.ui.custom_ui_elements import bind, set_value
from marimapper.ui.state import MMState
from marimapper.ui.status_strip import StatusStrip
from marimapper.ui.ui_style import (
    GAP_FILLED_TEXT,
    MERGED_TEXT,
    RECONSTRUCTED_TEXT,
    colored_number,
)

NO_LIMIT = -1

DEFAULT_MARK = " (default)"

# colmap's camera models, by how much lens distortion each solves for: 0, 1,
# 4 and 8 values. The project file keeps colmap's names.
DISTORTION_LEVELS = {
    "SIMPLE_PINHOLE": "None",
    "SIMPLE_RADIAL": "Low",
    "OPENCV": "Medium",
    "FULL_OPENCV": "High",
}
MODEL_FOR_LEVEL = {level: model for model, level in DISTORTION_LEVELS.items()}


def model_label(model: str) -> str:
    """The camera model as the dropdown offers it: the default says so."""
    label = DISTORTION_LEVELS.get(model, model)
    return label + DEFAULT_MARK if model == DEFAULT_CAMERA_MODEL else label


def model_from(label: str) -> str:
    """The colmap camera model a dropdown entry stands for."""
    label = label.removesuffix(DEFAULT_MARK)
    return MODEL_FOR_LEVEL.get(label, label)


def parse_delay(text: str):
    """Seconds typed into the delay box, or None while it isn't a number."""
    try:
        seconds = float(text.strip())
    except ValueError:
        return None
    return seconds if 0 <= seconds < float("inf") else None


def delay_text(seconds: float) -> str:
    return f"{seconds:g}"


class ReconstructionPanel:

    def __init__(self, gui: viser.GuiApi, state: MMState):

        with gui.add_folder("Reconstruct"):
            self.reconstruction_status = gui.add_markdown("Done")
            self.auto_reconstruct_checkbox = gui.add_checkbox(
                "Auto-reconstruct",
                state.auto_reconstruct,
                hint="Rebuild the map whenever the scans or these settings "
                "change. Turn it off to make several changes and rebuild "
                "once.",
            )
            self.reconstruct_delay_text = gui.add_text(
                "Delay (s)",
                delay_text(state.reconstruct_delay),
                visible=state.auto_reconstruct,
                hint="While a scan runs, how long to wait after one "
                "reconstruction before starting the next. 0 keeps up as "
                "fast as it can; more leaves the machine some room.",
            )
            self.reconstruct_now_button = gui.add_button(
                "Reconstruct now",
                icon=viser.Icon.REFRESH,
                visible=not state.auto_reconstruct,
            )

        with gui.add_folder("Statistics"):
            self.statistics = gui.add_markdown("some statistics here")
            # every LED from the lowest to the highest any scan swept
            self.status_strip = StatusStrip(gui)

        with gui.add_folder("Post-processing"):
            self.gap_fill_number = gui.add_number(
                "Max gap fill",
                state.led_fill,
                min=NO_LIMIT,
                step=1,
                hint="The most missing LEDs in a row that are filled in "
                "between their neighbours. -1 is no limit.",
            )
            self.spacing_error_number = gui.add_number(
                "Max spacing error",
                state.interpolation_max_error,
                min=NO_LIMIT,
                step=0.05,
                hint="How far a gap's ends may be from where even spacing "
                "would put them, as a fraction of the spacing, for the gap "
                "to be filled. 0.2 is within 20%. -1 is no limit.",
            )

            self.camera_model_dropdown = gui.add_dropdown(
                "Lens distortion",
                tuple(model_label(model) for model in CAMERA_MODELS),
                initial_value=model_label(state.camera_model),
                hint="How much lens bending to correct for. Start with None; "
                "go up only if straight runs of LEDs come out curved. Each "
                "step needs more LEDs, and too few makes the map worse or "
                "leaves cameras unplaced. (colmap's SIMPLE_PINHOLE, "
                "SIMPLE_RADIAL, OPENCV and FULL_OPENCV.)",
            )

        with gui.add_folder("Orientation"):
            self.reset_transform_button = gui.add_button(
                "Reset transform",
                icon=viser.Icon.ROTATE,
                hint="Puts the map back where the reconstruction left it.",
            )

        bind(self.gap_fill_number, state, "led_fill")
        bind(self.spacing_error_number, state, "interpolation_max_error")
        bind(self.camera_model_dropdown, state, "camera_model", model_from)

    def render(self, state: MMState, leds_3d: list, capture=None):
        self.reconstruction_status.content = (
            "Reconstructing" if state.reconstructing else "Done"
        )
        set_value(self.auto_reconstruct_checkbox, state.auto_reconstruct)
        self.reconstruct_now_button.visible = not state.auto_reconstruct
        self.reconstruct_delay_text.visible = state.auto_reconstruct
        # only when it says something else, or it fights "1." on the way to "1.5"
        if parse_delay(self.reconstruct_delay_text.value) != state.reconstruct_delay:
            set_value(self.reconstruct_delay_text, delay_text(state.reconstruct_delay))
        self.reconstruct_now_button.disabled = state.reconstructing

        # each count in the colour its LEDs are drawn in the map
        self.statistics.content = (
            f"{colored_number(state.reconstructed_count, RECONSTRUCTED_TEXT)} "
            f"LEDs reconstructed from **{len(state.active_scans())}** scans\n\n"
            f"{colored_number(state.gap_filled_count, GAP_FILLED_TEXT)} gap filled, "
            f"{colored_number(state.merged_count, MERGED_TEXT)} merged"
        )
        self.status_strip.render(state, leds_3d, capture)

        set_value(self.gap_fill_number, state.led_fill)
        set_value(self.spacing_error_number, state.interpolation_max_error)
        set_value(self.camera_model_dropdown, model_label(state.camera_model))

        self.reset_transform_button.disabled = state.map_transform.is_identity()
