import viser

from marimapper.backends import backend_utils
from marimapper.database_populator import CAMERA_MODELS, DEFAULT_CAMERA_MODEL
from marimapper.ui.commands import from_a_person
from marimapper.ui import custom_ui_elements as viser_custom

from marimapper.ui import ranges
from marimapper.ui import exports
from marimapper.ui import movement
from marimapper.ui import backends
from marimapper.ui.state import MMState
from marimapper.ui.status_strip import StatusStrip
from marimapper.ui.ui_style import (
    BELOW_EVERYTHING,
    CONNECT,
    CONNECT_ICONS,
    GAP_FILLED_TEXT,
    MERGED_TEXT,
    RECONSTRUCTED_TEXT,
    SCAN_ICONS,
    SCAN_LABELS,
    colored_number,
    draw_toggle,
)


def set_value(handle, value):
    """Write a widget only when it would change: writing always fights typing."""
    if handle.value != value:
        handle.value = value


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


def delay_text(seconds: float) -> str:
    return f"{seconds:g}"


# viser can't choose a tab from the server. A picture that fails to load runs
# its onerror in the browser, which presses Capture: once per project, so a
# panel shown again (collapsed and expanded, say) doesn't jump back. Pressed
# and clicked: viser 1.1's tabs choose on pointer down, 1.0's on click.
OPEN_CAPTURE_TAB = (
    '<img src="data:," alt="" style="display:none" onerror="'
    "if (window.mmProject !== {n}) {{ window.mmProject = {n};"
    " var tab = Array.from(document.querySelectorAll('[role=tab]'))"
    ".find(function (t) {{ return t.textContent.trim() === 'Capture'; }});"
    " if (tab) {{ var press = {{bubbles: true, isPrimary: true, pointerId: 1,"
    " pointerType: 'mouse', button: 0}};"
    " tab.dispatchEvent(new PointerEvent('pointerdown', press));"
    " tab.dispatchEvent(new PointerEvent('pointerup', press));"
    ' tab.click(); }} }}">'
)


def open_capture_tab(opened: int) -> str:
    """What the hidden HTML holds after the nth project: nothing before the first."""
    return OPEN_CAPTURE_TAB.format(n=opened) if opened else ""


class MarimapperSidebar:

    def __init__(self, gui: viser.GuiApi, state: MMState):

        self.state = state

        self.project_name_text = gui.add_markdown("Unknown")
        # outside the tabs: an inactive tab's contents aren't in the page
        self.capture_tab_opener = gui.add_html("")

        self.tabs = gui.add_tab_group()

        with self.tabs.add_tab("Capture", icon=viser.Icon.DEVICE_COMPUTER_CAMERA):

            # filled in by CameraPanel
            self.camera_folder = gui.add_folder("Camera")

            self.backend_folder = gui.add_folder("Backend")
            with self.backend_folder:
                self.backend_dropdown = gui.add_dropdown(
                    "Backend Type", backends.choices(), initial_value=backends.CHOOSE
                )
                self.led_driver_ui = None
                # pinned under the driver's settings, which are added later
                self.led_driver_connect = gui.add_button(
                    "Connect",
                    color=CONNECT,
                    icon=CONNECT_ICONS[0],
                    order=BELOW_EVERYTHING,
                    hint="Opens the LED driver. Nothing can light an LED "
                    "until this is done.",
                )

            with gui.add_folder("Configure"):
                self.configure_button = gui.add_button(
                    "Configure",
                    icon=viser.Icon.ADJUSTMENTS,
                    hint="Look through the camera at the exposure a scan uses, "
                    "and set what counts as an LED. Scanning waits for this.",
                )

            with gui.add_folder("Scan Control"):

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

        # filled in by ScanList: the tab holds nothing else, so no folder
        self.scans_tab = self.tabs.add_tab("Scans", icon=viser.Icon.LIST)

        with self.tabs.add_tab("Reconstruction", icon=viser.Icon.CIRCUIT_CHANGEOVER):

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
                self.reconstruction_statistics = gui.add_markdown(
                    "some statistics here"
                )
                # every LED from the lowest to the highest any scan swept
                self.status_strip = StatusStrip(gui)

            with gui.add_folder("Post-processing"):
                self.reconstruction_processing_gap_fill_number = gui.add_number(
                    "Max gap fill",
                    state.led_fill,
                    min=NO_LIMIT,
                    step=1,
                    hint="The most missing LEDs in a row that are filled in "
                    "between their neighbours. -1 is no limit.",
                )
                self.reconstruction_processing_spacing_error_number = gui.add_number(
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

        with self.tabs.add_tab("File", icon=viser.Icon.FOLDER):

            with gui.add_folder("Project"):
                self.file_project_load_button = gui.add_button(
                    "Load Project", icon=viser.Icon.FOLDER_OPEN
                )
                self.file_project_new_button = gui.add_button(
                    "New Project", icon=viser.Icon.FILE_PLUS
                )

            with gui.add_folder("Export"):
                self.export_2d_button = gui.add_button(
                    exports.SCANS_2D,
                    icon=viser.Icon.DOWNLOAD,
                    hint="Downloads a zip, one index,u,v CSV per enabled scan.",
                )
                self.export_3d_button = gui.add_button(
                    exports.MAP_3D_KIND,
                    icon=viser.Icon.DOWNLOAD,
                    hint="Downloads the reconstruction as index,x,y,z with normals.",
                )
                self.export_3d_ply_button = gui.add_button(
                    exports.MAP_3D_KIND_PLY,
                    icon=viser.Icon.DOWNLOAD,
                    hint="Downloads the reconstruction as a PLY point cloud, "
                    "one vertex per LED index.",
                )
                # one per driver offering its own map file
                self.export_driver_buttons = {
                    spec.download_label(): gui.add_button(
                        spec.download_label(),
                        icon=viser.Icon.DOWNLOAD,
                        hint=f"Downloads the reconstruction as a {spec.name} map.",
                    )
                    for spec in backend_utils.downloads()
                }

            self.upload_folder = gui.add_folder("Upload")
            with self.upload_folder:
                self.upload_map_button = gui.add_button(
                    "Upload map",
                    icon=viser.Icon.SEND,
                    hint="Sends the reconstruction to the connected controller. "
                    "Connect it under Capture first.",
                )

        @self.backend_dropdown.on_update
        @from_a_person
        def _(event):
            self.state.backend = backends.name_for(self.backend_dropdown.value)

        self.bind(self.reconstruction_processing_gap_fill_number, "led_fill")
        self.bind(
            self.reconstruction_processing_spacing_error_number,
            "interpolation_max_error",
        )
        self.bind(self.camera_model_dropdown, "camera_model", model_from)

        @self.check_movement_dropdown.on_update
        @from_a_person
        def _(event):
            tolerance = movement.tolerance_from(self.check_movement_dropdown.value)
            self.state.check_movement = tolerance is not None
            if tolerance is not None:
                self.state.movement_tolerance = tolerance

        self.bind(self.scan_range_text, "scan_range")

    def bind(self, handle, field_name: str, read=lambda value: value):
        """Somebody changing the widget writes the state; read turns what it
        shows into what is kept."""

        @handle.on_update
        @from_a_person
        def _(event):
            setattr(self.state, field_name, read(handle.value))

    def set_led_driver_ui(self, led_driver_ui):
        self.led_driver_ui = led_driver_ui

    def render(self, state: MMState, configuring: bool = False, capture=None):
        """Write the state out to the widgets: the only place that does.

        capture is the scan in flight, which the strip and speed line show.
        """

        self.project_name_text.content = state.name if state.name else "Unknown"
        opener = open_capture_tab(state.projects_opened)
        if self.capture_tab_opener.content != opener:
            self.capture_tab_opener.content = opener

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
        self.reconstruction_statistics.content = (
            f"{colored_number(state.reconstructed_count, RECONSTRUCTED_TEXT)} "
            f"LEDs reconstructed from **{len(state.active_scans())}** scans\n\n"
            f"{colored_number(state.gap_filled_count, GAP_FILLED_TEXT)} gap filled, "
            f"{colored_number(state.merged_count, MERGED_TEXT)} merged"
        )

        set_value(self.backend_dropdown, backends.chosen(state.backend))
        set_value(self.scan_range_text, state.scan_range)
        self.scan_range_summary.content = ranges.describe(
            state.scan_range, state.backend_leds if state.backend_connected else None
        )

        # a scan in flight owns the strip; after, it is grey again
        if capture is not None:
            self.scan_progress.sweep(
                capture.led_ids, capture.results(), lit=capture.lit()
            )
        else:
            self.scan_progress.show(ranges.selection(state.scan_range))
        set_value(self.reconstruction_processing_gap_fill_number, state.led_fill)
        set_value(
            self.reconstruction_processing_spacing_error_number,
            state.interpolation_max_error,
        )
        set_value(self.camera_model_dropdown, model_label(state.camera_model))
        offered = movement.choices(state.movement_tolerance)
        if tuple(self.check_movement_dropdown.options) != offered:
            self.check_movement_dropdown.options = offered
        set_value(
            self.check_movement_dropdown,
            movement.label(state.check_movement, state.movement_tolerance),
        )
        # read once, as a scan starts: changing it mid-scan would do nothing
        self.check_movement_dropdown.disabled = state.scanning

        self.scan_speed.visible = state.scanning
        if capture is not None:
            self.scan_speed.content = scan_speed(*capture.progress())
        self.reset_transform_button.disabled = state.map_transform.is_identity()

        self.configure_button.label = (
            "Reconfigure" if state.camera.prepared else "Configure"
        )
        self.configure_button.disabled = bool(state.why_not_configure()) or configuring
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

        self.file_project_load_button.disabled = state.mid_scan()
        self.file_project_new_button.disabled = state.mid_scan()

        # greyed out with Start Scan, unless the range itself is what's wrong
        self.scan_range_text.disabled = bool(state.why_not_ready_to_scan())

        self.export_2d_button.disabled = not state.active_scans()
        self.export_3d_button.disabled = state.reconstructed_count == 0
        self.export_3d_ply_button.disabled = state.reconstructed_count == 0
        for button in self.export_driver_buttons.values():
            button.disabled = state.reconstructed_count == 0

        self.upload_folder.visible = bool(state.upload_to)
        self.upload_map_button.label = (
            "Uploading..."
            if state.uploading_map
            else f"Upload map to {state.upload_to}"
        )
        self.upload_map_button.disabled = bool(state.why_not_upload())

        # the driver is built in the backend thread, so its settings are fixed
        if self.led_driver_ui is not None:
            self.led_driver_ui.disabled(state.backend_connected)

        self.backend_dropdown.disabled = state.backend_connected
        draw_toggle(
            self.led_driver_connect,
            on=state.backend_connected,
            busy=state.connecting,
            ready=bool(state.backend),
            blocked=state.scanning,
        )
