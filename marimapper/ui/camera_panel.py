"""Which camera this project uses, its settings, and its preview.

The same shape as the backend's panel: choose a camera, fill in what it needs
(a stream's address; a webcam's size and format, under Advanced), then
Connect. Built once and updated in place, so the preview and list survive.
"""

from argparse import ArgumentTypeError
from typing import Optional, Union

import numpy as np
import viser

from marimapper.camera import parse_device, shrunk

from marimapper.ui.commands import CommandQueue, from_a_person
from marimapper.ui.settings import Setting, kind_of, widget_for
from marimapper.ui.custom_ui_elements import set_value
from marimapper.ui.state import (
    FOURCCS,
    NO_CAMERA,
    STREAM,
    WEBCAM,
    CameraConfig,
    MMState,
)
from marimapper.ui.ui_style import CONNECT, CONNECT_ICONS, draw_toggle

PREVIEW_SIZE = (240, 320, 3)

CHOOSE = "Choose your camera"
WEB_STREAM = "Web stream"
SAME_CAMERA_WARNING = (
    "**This project already has scans.** Use the camera they were taken "
    "with, at the same size: a different one won't line up with them."
)
# the same, once the scans say what size they were taken at
SAME_SIZE_WARNING = (
    "**This project already has scans, taken at {taken}.** Use the camera "
    "they were taken with, at {taken}: a different one won't line up with them."
)
OTHER_SIZE_WARNING = (
    "**This project has scans taken at {taken}, not {now}.** Scans with "
    "different resolutions may not reconstruct."
)

_DEFAULT = CameraConfig()

# what a webcam is asked for; a stream's size and format are set at its source
WEBCAM_SETTINGS = (
    Setting(
        "width",
        "Width",
        _DEFAULT.width,
        "Capture width in pixels. The camera has to deliver exactly this "
        "size, or Connect says what it gave instead.",
    ),
    Setting("height", "Height", _DEFAULT.height, "Capture height in pixels."),
    Setting(
        "fourcc",
        "Format",
        _DEFAULT.fourcc,
        "How the webcam sends its frames. Auto lets it choose; many USB "
        "webcams need MJPG for their larger sizes.",
        choices=FOURCCS,
    ),
)


def device_from(text: str) -> Optional[Union[int, str]]:
    """A camera number or a stream URL, or None while it isn't one yet."""
    try:
        return parse_device(text)
    except ArgumentTypeError:
        return None


def camera_label(index: int, name: str) -> str:
    """The index tells apart two of a model."""
    return f"{index}: {name}"


def choices(state: MMState) -> tuple:
    labels = [camera_label(index, name) for index, name in state.available_cameras]

    # one chosen but not plugged in stays listed, so it can be connected once it is
    camera = state.camera
    listed = {index for index, _ in state.available_cameras}
    if camera.source == WEBCAM and camera.device not in listed:
        labels.append(camera_label(camera.device, "not found"))

    return (CHOOSE, *labels, WEB_STREAM)


def chosen(state: MMState) -> str:
    camera = state.camera
    if camera.source == STREAM:
        return WEB_STREAM
    if camera.source != WEBCAM:
        return CHOOSE
    names = dict(state.available_cameras)
    return camera_label(camera.device, names.get(camera.device, "not found"))


def choice_for(label: str) -> tuple:
    """(source, value) for a dropdown entry. A stream keeps the address it had."""
    if label == WEB_STREAM:
        return STREAM, None
    try:
        return WEBCAM, int(label.split(":", 1)[0])
    except ValueError:
        return NO_CAMERA, None


def size_of(taken_at: str) -> str:
    """ "1920x1080 MJPG" -> "1920x1080": the same size in another format lines up."""
    return taken_at.split(" ", 1)[0]


def warning(state: MMState) -> str:
    """What to say about the project's scans and this camera; "" for nothing."""
    if not state.scans:
        return ""
    now = size_of(state.camera.taken_at())
    sizes = {size_of(scan.taken_at) for scan in state.scans if scan.taken_at}
    other = sorted(sizes - {now})
    if now and other:
        return OTHER_SIZE_WARNING.format(taken=" and ".join(other), now=now)
    if sizes:
        return SAME_SIZE_WARNING.format(taken=" and ".join(sorted(sizes)))
    # taken before sizes were kept, or imported: nothing to say it in
    return SAME_CAMERA_WARNING


def placeholder() -> np.ndarray:
    """Flat grey, so a camera that isn't open doesn't look like a dead feed."""
    return np.full(PREVIEW_SIZE, 40, dtype=np.uint8)


class CameraPanel:

    def __init__(self, gui: viser.GuiApi, container, commands: CommandQueue, app):
        self._gui = gui
        self._container = container
        self._commands = commands
        self._app = app
        self._handles: list = []
        self._warning = None
        self._device = None
        self._address = None
        self._advanced = None
        self._settings: dict = {}
        self._connect = None
        self._preview = None
        self._live = False  # showing a camera's picture, not the grey

    def render(self, state: MMState):
        if self._device is None:
            self.build(state)

        said = warning(state)
        self._warning.visible = bool(said)
        if said and self._warning.content != said:
            self._warning.content = said

        offered = choices(state)
        if tuple(self._device.options) != offered:
            self._device.options = offered
        set_value(self._device, chosen(state))

        camera = state.camera
        self._address.visible = camera.source == STREAM
        # only when it says something else, or it fights typing "http:"
        if camera.source == STREAM and camera.address:
            if device_from(self._address.value) != camera.address:
                self._address.value = camera.address

        # its values are written by fill(), not here: writing fights typing
        self._advanced.visible = camera.source == WEBCAM

        self.lock(state)

        draw_toggle(
            self._connect,
            on=state.camera_up() or state.camera_closing,
            busy=state.camera_opening or state.camera_closing,
            ready=camera.opens() is not None,
            blocked=state.scanning,
        )

        # let go of: the last picture would look like a frozen feed
        if self._live and not state.camera_connected:
            self._preview.image = placeholder()
            self._live = False

    def fill(self, state: MMState) -> None:
        """A project arriving: its webcam settings into their boxes."""
        for name, handle in self._settings.items():
            set_value(handle, getattr(state.camera, name))

    @staticmethod
    def locked(state: MMState) -> bool:
        """Settings are fixed while it is open, as the backend's are."""
        return (
            state.scanning
            or state.camera_opening
            or state.camera_closing
            or state.camera_connected
        )

    def lock(self, state: MMState) -> None:
        locked = self.locked(state)
        for handle in (self._device, self._address, *self._settings.values()):
            if handle.disabled != locked:
                handle.disabled = locked

    def build(self, state: MMState):
        with self._container:
            self._warning = self._add(self._gui.add_markdown(SAME_CAMERA_WARNING))
            self.add_device(state)
            self.add_address()
            self.add_advanced(state)
            self.add_view()
            # last, as the backend's is: below everything it opens with
            self.add_connect()

    def _add(self, handle):
        self._handles.append(handle)
        return handle

    def add_device(self, state: MMState):
        device = self._device = self._add(
            self._gui.add_dropdown(
                "Camera",
                choices(state),
                initial_value=chosen(state),
                hint="Which camera to look through. Choose one, set it up "
                "below, then Connect. A web stream is the address of a network "
                "camera or a phone streaming app.",
            )
        )

        @device.on_update
        @from_a_person
        def _(event):
            self._commands.later(
                self._app.choose_camera, *choice_for(event.target.value)
            )

    def add_address(self):
        address = self._address = self._add(
            self._gui.add_text(
                "Address",
                "",
                visible=False,
                hint="The stream's address, such as http://192.168.1.20:8080/video "
                "or rtsp://...",
            )
        )

        @address.on_update
        @from_a_person
        def _(event):
            found = device_from(event.target.value)
            if isinstance(found, str):  # an address, not a camera number
                self._commands.later(self._app.choose_camera, STREAM, found)

    def add_advanced(self, state: MMState):
        """A webcam's size and format: 640x480 and Auto suit most, so tucked away."""
        self._advanced = self._add(
            self._gui.add_folder("Advanced", expand_by_default=False, visible=False)
        )
        saved = {s.name: getattr(state.camera, s.name) for s in WEBCAM_SETTINGS}
        with self._advanced:
            for setting in WEBCAM_SETTINGS:
                handle = self._add(widget_for(self._gui, setting, saved))
                handle.on_update(from_a_person(self.changed(setting)))
                self._settings[setting.name] = handle

    def changed(self, setting: Setting):
        def handler(event):
            value = event.target.value
            if kind_of(setting) is int:
                value = int(value)
            self._commands.later(self._app.cameras.change, **{setting.name: value})

        return handler

    def add_connect(self):
        connect = self._connect = self._add(
            self._gui.add_button(
                "Connect",
                color=CONNECT,
                icon=CONNECT_ICONS[0],
                hint="Opens the camera with these settings. Configure and "
                "scanning wait for this.",
            )
        )

        @connect.on_click
        @from_a_person
        def _(event):
            self._commands.later(
                self._app.disconnect_camera
                if self._app.state.camera_connected
                else self._app.connect_camera
            )

    def add_view(self):
        """The preview, on the placeholder until frames arrive and after."""
        self._preview = self._add(self._gui.add_image(placeholder(), label="Preview"))

    def show_frame(self, image) -> None:
        """An RGB frame, shrunk to this panel's size before viser encodes it."""
        if self._preview is not None:
            self._preview.image = shrunk(image, (PREVIEW_SIZE[1], PREVIEW_SIZE[0]))
            self._live = True
