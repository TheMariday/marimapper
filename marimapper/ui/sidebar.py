import viser

from marimapper.backends import backend_utils
from marimapper.led import LedMap
from marimapper.ui.commands import from_a_person

from marimapper.ui import exports
from marimapper.ui import backends
from marimapper.ui.custom_ui_elements import set_value
from marimapper.ui import flat_views
from marimapper.ui.flat_views import ViewPicker
from marimapper.ui.reconstruction_panel import ReconstructionPanel
from marimapper.ui.scan_control import ScanControl
from marimapper.ui.state import MMState
from marimapper.ui.ui_style import (
    BELOW_EVERYTHING,
    CONNECT,
    CONNECT_ICONS,
    draw_toggle,
)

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
    """The tabs, and the one place that writes the state out to them.

    The Camera folder and the Scans tab are filled in by CameraPanel and
    ScanList; Scan Control and the Reconstruction tab are their own panels,
    drawn from render() here.
    """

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

            self.scan_control = ScanControl(gui, state)

        # filled in by ScanList: the tab holds nothing else, so no folder
        self.scans_tab = self.tabs.add_tab("Scans", icon=viser.Icon.LIST)

        with self.tabs.add_tab("Reconstruction", icon=viser.Icon.CIRCUIT_CHANGEOVER):
            self.reconstruction = ReconstructionPanel(gui, state)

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
                self.export_view_picker = ViewPicker(
                    gui,
                    state,
                    "View",
                    hint="Which flat view the 2D map is: the map seen along "
                    "X, Y (down onto the floor) or Z. The scene shows it as "
                    "a shadow. None shows nothing and exports nothing.",
                )
                self.export_2d_map_button = gui.add_button(
                    exports.MAP_2D_KIND,
                    icon=viser.Icon.DOWNLOAD,
                    hint="Downloads the reconstruction flattened to the view "
                    "above, as index,u,v from 0 to 1.",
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

    def set_led_driver_ui(self, led_driver_ui):
        self.led_driver_ui = led_driver_ui

    def render(
        self,
        state: MMState,
        configuring: bool = False,
        capture=None,
        leds_3d=None,
    ):
        """Write the state out to the widgets: the only place that does.

        capture is the scan in flight, which the strips and speed line show;
        leds_3d is the map on show, which the reconstruction strip colours by.
        """

        self.project_name_text.content = state.name if state.name else "Unknown"
        opener = open_capture_tab(state.projects_opened)
        if self.capture_tab_opener.content != opener:
            self.capture_tab_opener.content = opener

        self.scan_control.render(state, capture)
        # as it is: the strip knows a map it has drawn by its id
        self.reconstruction.render(
            state, LedMap.empty() if leds_3d is None else leds_3d, capture
        )
        self.export_view_picker.render(state)

        set_value(self.backend_dropdown, backends.chosen(state.backend))

        self.configure_button.label = (
            "Reconfigure" if state.camera.prepared else "Configure"
        )
        self.configure_button.disabled = bool(state.why_not_configure()) or configuring

        self.file_project_load_button.disabled = state.mid_scan()
        self.file_project_new_button.disabled = state.mid_scan()

        self.export_2d_button.disabled = not state.active_scans()
        self.export_3d_button.disabled = state.reconstructed_count == 0
        self.export_3d_ply_button.disabled = state.reconstructed_count == 0
        self.export_2d_map_button.disabled = bool(state.why_not_export_2d())
        self.export_2d_map_button.label = exports.map_2d_label(
            flat_views.short_label(state.chosen_view())
        )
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
