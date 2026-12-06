"""Wires the sidebar's buttons to the command queue.

These run on viser's threads, so they only queue work for the loop.
"""

from marimapper.ui import custom_ui_elements as viser_custom
from marimapper.ui import dialogs
from marimapper.ui import exports
from marimapper.ui.commands import CommandQueue, from_a_person
from marimapper.ui.reconstruction_panel import parse_delay
from marimapper.ui.sidebar import download_kind
from marimapper.ui.state import MMState


class Controls:
    def __init__(self, server, sidebar, state: MMState, commands: CommandQueue, app):
        self._state = state
        self._commands = commands
        self._app = app

        scan_control, reconstruction = sidebar.scan_control, sidebar.reconstruction
        scan_control.scan_button.on_click(self.toggle_scan)
        reconstruction.reset_transform_button.on_click(self.reset_transform)
        sidebar.file_project_load_button.on_click(self.open_a_project)
        sidebar.file_project_new_button.on_click(self.new_project)
        sidebar.export_2d_button.on_click(self.export(exports.SCANS_2D))
        sidebar.export_3d_button.on_click(self.export(exports.MAP_3D_KIND))
        sidebar.download_map_button.on_click(self.download_map)
        sidebar.upload_map_button.on_click(self.upload_map)
        sidebar.backend_dropdown.on_update(self.change_backend)
        reconstruction.gap_fill_number.on_update(self.reconstruct)
        reconstruction.spacing_error_number.on_update(self.reconstruct)
        reconstruction.camera_model_dropdown.on_update(self.reconstruct)
        reconstruction.auto_reconstruct_checkbox.on_update(self.set_auto_reconstruct)
        reconstruction.reconstruct_now_button.on_click(self.reconstruct_now)
        reconstruction.reconstruct_delay_text.on_update(self.set_reconstruct_delay)
        sidebar.led_driver_connect.on_click(self.toggle_connected)
        sidebar.configure_button.on_click(self.configure)

        server.on_client_connect(self.client_arrived)
        server.on_client_disconnect(self.client_left)

    async def client_left(self, client):
        """Async, so viser runs it on its own loop rather than its thread
        pool: at Ctrl-C the browsers go after the pool has shut, and a call
        handed to it raised "cannot schedule new futures after shutdown".
        It only queues, so it never holds the loop up."""
        self._commands.later(self._app.browser_left, client)

    def client_arrived(self, client):
        if not self._state.name:
            self.splash(client, welcome=True)
        self._commands.later(self._app.browser_arrived, client)

    def splash(self, client, welcome=False, allow_new=True):
        dialogs.open_a_project(
            client, self._commands, self._app, self._state.name, welcome, allow_new
        )

    def open_a_project(self, event):
        self.splash(event.client, allow_new=False)

    def new_project(self, event):
        dialogs.name_a_project(event.client, self._commands, self._app)

    @from_a_person
    def upload_map(self, event):
        self._commands.later(self._app.led_backend.upload_map)

    def download_map(self, event):
        """The chosen backend's map file: which one is read at the click."""
        kind = download_kind(self._state)
        self._commands.later(self._app.export, kind, event.client)

    def export(self, kind: str):
        """A handler for one format, sending the file to the browser that asked."""
        return lambda event: self._commands.later(self._app.export, kind, event.client)

    @from_a_person
    def toggle_scan(self, event):
        """Start Scan starts; Stop Scan asks first."""
        if self._state.scanning:
            self.stop_scan(event)
        else:
            self._commands.later(self._app.scanning.begin)

    def stop_scan(self, event):
        viser_custom.get_confirmation(
            client=event.client,
            message="Are you sure you want to stop the current scan?",
            yes_lambda=lambda: self._commands.later(self._app.scanning.stop),
        )

    @from_a_person
    def toggle_connected(self, event):
        self._commands.later(
            self._app.led_backend.disconnect
            if self._state.backend_connected
            else self._app.led_backend.connect
        )

    @from_a_person
    def configure(self, event):
        self._commands.later(self._app.configure.start, event.client)

    @from_a_person
    def change_backend(self, event):
        self._commands.later(self._app.led_backend.choose, self._state.backend)

    @from_a_person
    def reset_transform(self, event):
        self._commands.later(self._app.mapping.reset_transform)

    @from_a_person
    def set_auto_reconstruct(self, event):
        self._commands.later(self._app.mapping.set_auto_reconstruct, event.target.value)

    @from_a_person
    def set_reconstruct_delay(self, event):
        seconds = parse_delay(event.target.value)
        if seconds is not None:  # "1." on the way to "1.5" is not a mistake
            self._commands.later(self._app.mapping.set_reconstruct_delay, seconds)

    def reconstruct_now(self, event):
        self._commands.later(self._app.mapping.reconstruct_now)

    @from_a_person
    def reconstruct(self, event):
        self._commands.later(self._app.mapping.request_reconstruction)
