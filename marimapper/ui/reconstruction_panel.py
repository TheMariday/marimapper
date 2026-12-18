"""The Reconstruction tab: when to rebuild, what it made, how gaps are filled, which way up."""

import viser

from marimapper.database_populator import CAMERA_MODELS, DEFAULT_CAMERA_MODEL
from marimapper.led import GAP_SHAPES
from marimapper.scene import (
    CAMERA_SCALES,
    LABEL_SCALES,
    LED_SIZES,
    NORMAL_SCALES,
    STRIP_SIZES,
    within,
)
from marimapper.ui.custom_ui_elements import bind, set_value
from marimapper.ui.state import MMState
from marimapper.ui.status_strip import GapList, StatusStrip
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


# the View folder's checkboxes: project field -> (label, hint)
VIEW_TOGGLES = {
    "show_strips": (
        "Strips",
        "The tape joining each LED to the next, its back dark where it faces away.",
    ),
    "show_normals": ("Normals", "A line the way each LED faces."),
    "show_cameras": (
        "Cameras",
        "Every scan's camera, with the LEDs it saw and its name.",
    ),
    "show_camera_names": ("Scan names", "Each camera's scan name, from the Scans tab."),
    "show_floor_grid": ("Floor grid", "The floor grid and the origin's axes."),
}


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
                "Reconstruct Now",
                icon=viser.Icon.REFRESH,
                visible=not state.auto_reconstruct,
            )
            self.camera_model_dropdown = gui.add_dropdown(
                "Distortion correction",
                tuple(model_label(model) for model in CAMERA_MODELS),
                initial_value=model_label(state.camera_model),
                hint="How much lens distortion to correct for. Start with None; "
                "go up to Low if straight runs of LEDs come out curved or "
                "LEDs keep conflicting. Each step needs more LEDs, and too "
                "few makes the map worse or leaves cameras unplaced. (colmap's "
                "SIMPLE_PINHOLE, "
                "SIMPLE_RADIAL, OPENCV and FULL_OPENCV.)",
            )

        with gui.add_folder("Statistics"):
            self.statistics = gui.add_markdown("some statistics here")
            # every LED from the lowest to the highest any scan swept
            self.status_strip = StatusStrip(gui)
            self.gap_list = GapList(gui)

        with gui.add_folder("Post-processing"):
            self.gap_filling_checkbox = gui.add_checkbox(
                "Fill gaps",
                state.gap_filling,
                hint="Place the LEDs no scan found between the neighbours "
                "either side of them. On, the settings for how shows below it; "
                "off, only LEDs a scan found are placed.",
            )
            self.gap_shape_dropdown = gui.add_dropdown(
                "Gap fill shape",
                tuple(shape.capitalize() for shape in GAP_SHAPES),
                initial_value=state.gap_shape.capitalize(),
                hint="How the LEDs filled into a gap run between its ends. "
                "Straight: along the line between them. Curved: along a curve "
                "that follows the strip either side, much closer on bends, "
                "but a little off on a straight strip that was measured noisily.",
            )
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

        with gui.add_folder("Orientation"):
            self.reset_transform_button = gui.add_button(
                "Reset Transform",
                icon=viser.Icon.ROTATE,
                hint="Puts the map back where the reconstruction left it.",
            )

        with gui.add_folder("View"):
            # what is drawn, then how big: each the LEDs, then the cameras.
            # Field on the project -> its checkbox
            self.view_checkboxes = {
                field_name: gui.add_checkbox(
                    label, getattr(state, field_name), hint=hint
                )
                for field_name, (label, hint) in VIEW_TOGGLES.items()
            }
            self.led_size_slider = gui.add_slider(
                "LED size",
                min=LED_SIZES[0],
                max=LED_SIZES[1],
                step=0.05,
                initial_value=state.led_size,
                hint="How wide each LED is drawn, as a share of how far "
                "apart the LEDs around it are: 1 is from one to the next.",
            )
            self.strip_size_slider = gui.add_slider(
                "Strip size",
                min=STRIP_SIZES[0],
                max=STRIP_SIZES[1],
                step=0.05,
                initial_value=state.strip_size,
                hint="How wide each strip is drawn, as a share of how far "
                "apart its LEDs are.",
            )
            self.normal_scale_slider = gui.add_slider(
                "Normal size",
                min=NORMAL_SCALES[0],
                max=NORMAL_SCALES[1],
                step=0.25,
                initial_value=state.normal_scale,
                hint="How long the line showing which way each LED faces is "
                "drawn, as a share of how far apart the LEDs around it are.",
            )
            self.camera_scale_slider = gui.add_slider(
                "Camera size",
                min=CAMERA_SCALES[0],
                max=CAMERA_SCALES[1],
                step=0.1,
                initial_value=state.camera_scale,
                hint="How big each camera is drawn, with the LEDs it saw.",
            )
            self.label_scale_slider = gui.add_slider(
                "Scan name size",
                min=LABEL_SCALES[0],
                max=LABEL_SCALES[1],
                step=0.25,
                initial_value=state.label_scale,
                hint="How big each camera's scan name is drawn.",
            )

        bind(self.gap_fill_number, state, "led_fill")
        for field_name, checkbox in self.view_checkboxes.items():
            bind(checkbox, state, field_name)
        # its number box takes anything typed, 0 on the way to 0.1 included
        bind(
            self.led_size_slider,
            state,
            "led_size",
            lambda value: within(value, LED_SIZES),
        )
        bind(
            self.strip_size_slider,
            state,
            "strip_size",
            lambda value: within(value, STRIP_SIZES),
        )
        bind(
            self.normal_scale_slider,
            state,
            "normal_scale",
            lambda value: within(value, NORMAL_SCALES),
        )
        bind(
            self.camera_scale_slider,
            state,
            "camera_scale",
            lambda value: within(value, CAMERA_SCALES),
        )
        bind(
            self.label_scale_slider,
            state,
            "label_scale",
            lambda value: within(value, LABEL_SCALES),
        )
        bind(self.gap_filling_checkbox, state, "gap_filling")
        bind(self.spacing_error_number, state, "interpolation_max_error")
        bind(self.camera_model_dropdown, state, "camera_model", model_from)
        bind(self.gap_shape_dropdown, state, "gap_shape", str.lower)

    def render(self, state: MMState, leds_3d, capture=None):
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
            f"{colored_number(state.merged_count, MERGED_TEXT)} conflicting"
        )
        self.status_strip.render(state, leds_3d, capture)
        self.gap_list.render(state, leds_3d)

        set_value(self.gap_fill_number, state.led_fill)
        set_value(self.spacing_error_number, state.interpolation_max_error)
        set_value(self.camera_model_dropdown, model_label(state.camera_model))
        set_value(self.gap_shape_dropdown, state.gap_shape.capitalize())
        set_value(self.gap_filling_checkbox, state.gap_filling)
        for option in self.gap_options():
            option.visible = state.gap_filling

        self.reset_transform_button.disabled = state.map_transform.is_identity()

        for field_name, checkbox in self.view_checkboxes.items():
            set_value(checkbox, getattr(state, field_name))
        # no cameras, no names to show on them
        self.view_checkboxes["show_camera_names"].disabled = not state.show_cameras
        set_value(self.led_size_slider, state.led_size)
        set_value(self.strip_size_slider, state.strip_size)
        self.strip_size_slider.disabled = not state.show_strips
        set_value(self.normal_scale_slider, state.normal_scale)
        self.normal_scale_slider.disabled = not state.show_normals
        set_value(self.camera_scale_slider, state.camera_scale)
        set_value(self.label_scale_slider, state.label_scale)
        self.camera_scale_slider.disabled = not state.show_cameras
        self.label_scale_slider.disabled = not (
            state.show_cameras and state.show_camera_names
        )

    def gap_options(self) -> tuple:
        """What Fill gaps hides while it is off."""
        return (
            self.gap_shape_dropdown,
            self.gap_fill_number,
            self.spacing_error_number,
        )
