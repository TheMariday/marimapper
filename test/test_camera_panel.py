"""What the camera panel puts on screen, and what choosing in it asks for.

These drive a real viser server, because the panel is built out of viser
widgets and the question is which of them exist and what they say.
"""

from dataclasses import replace
from types import SimpleNamespace

import pytest
import viser

from marimapper.ui import camera_panel
from marimapper.ui.camera_panel import CHOOSE, WEB_STREAM, CameraPanel
from marimapper.ui.commands import CommandQueue, describe
from marimapper.ui.project import load, save
from marimapper.ui.state import (
    NO_CAMERA,
    STREAM,
    WEBCAM,
    CameraConfig,
    MMState,
    Scan,
)

PLUGGED_IN = ((0, "Logitech Webcam C930e"), (2, "Meta Quest 3"))


@pytest.fixture
def gui():
    server = viser.ViserServer(port=0, verbose=False)
    try:
        yield server.gui
    finally:
        server.stop()


class Wants:
    """Only what the panel reaches for."""

    def __init__(self, state):
        self.state = state
        self.cameras = self

    def choose_camera(self, source, value=None): ...

    def connect_camera(self): ...

    def disconnect_camera(self): ...

    def change(self, **changes): ...


def a_project(device=None, **state_changes):
    """A webcam by index, a stream by address ("" for none yet), or nothing."""
    state = MMState()
    if isinstance(device, int):
        state.camera = CameraConfig(source=WEBCAM, device=device)
    elif isinstance(device, str):
        state.camera = CameraConfig(source=STREAM, address=device)
    state.available_cameras = PLUGGED_IN
    for name, value in state_changes.items():
        setattr(state, name, value)
    return state


def build(gui, state):
    commands = CommandQueue()
    panel = CameraPanel(gui, gui.add_folder("Camera"), commands, Wants(state))
    panel.render(state)
    return panel, commands


def test_connect_sits_at_the_bottom_of_the_camera_folder(gui):
    """Under the preview, as the backend's sits under its settings."""
    panel, _ = build(gui, a_project(device=0))

    others = [h for h in panel._handles if h is not panel._connect]
    assert all(h.order < panel._connect.order for h in others)


def choose(panel, handle, value):
    """What a browser does: set the widget and fire its update."""
    handle.value = value
    for callback in handle._impl.update_cb:
        callback(SimpleNamespace(client=object(), target=handle))


def asked(commands) -> list:
    return [(describe(call), call.args) for call in commands.drain()]


# ---------------------------------------------------------- the dropdown


def test_it_offers_whatever_is_plugged_in_by_name(gui):
    panel, _ = build(gui, a_project())

    assert tuple(panel._device.options) == (
        CHOOSE,
        "0: Logitech Webcam C930e",
        "2: Meta Quest 3",
        WEB_STREAM,
    )


def test_a_new_project_starts_on_choose_your_camera(gui):
    panel, _ = build(gui, a_project())

    assert panel._device.value == CHOOSE


def test_it_shows_the_project_s_camera(gui):
    panel, _ = build(gui, a_project(device=2))

    assert panel._device.value == "2: Meta Quest 3"


def test_a_camera_plugged_in_appears_without_a_rebuild(gui):
    """The preview goes with a rebuild; the list changes every hot-plug."""
    state = a_project()
    panel, _ = build(gui, state)
    preview = panel._preview

    state.available_cameras = PLUGGED_IN + ((3, "USB Camera"),)
    panel.render(state)

    assert "3: USB Camera" in panel._device.options
    assert panel._preview is preview


def test_one_pulled_out_while_chosen_stays_until_the_loop_hears(gui):
    state = a_project(device=0)
    panel, _ = build(gui, state)

    state.available_cameras = ((2, "Meta Quest 3"),)
    panel.render(state)

    assert panel._device.value == "0: not found"


@pytest.mark.parametrize(
    "label, choice",
    [
        ("0: Logitech Webcam C930e", (WEBCAM, 0)),
        ("2: Meta Quest 3", (WEBCAM, 2)),
        (CHOOSE, (NO_CAMERA, None)),
    ],
)
def test_choosing_picks_a_camera(gui, label, choice):
    """Like the backend: picking one shows its settings; Connect opens it."""
    panel, commands = build(gui, a_project())

    choose(panel, panel._device, label)

    assert asked(commands) == [("choose_camera", choice)]


def click(handle):
    for callback in handle._impl.update_cb:
        callback(SimpleNamespace(client=object(), target=handle))


def test_connect_waits_for_something_to_open(gui):
    panel, _ = build(gui, a_project())

    assert panel._connect.label == "Connect"
    assert panel._connect.disabled


def test_connect_opens_the_chosen_camera(gui):
    panel, commands = build(gui, a_project(device=0))
    assert not panel._connect.disabled

    click(panel._connect)

    assert asked(commands) == [("connect_camera", ())]


def test_once_open_it_offers_to_disconnect(gui):
    panel, commands = build(gui, a_project(device=0, camera_connected=True))

    assert panel._connect.label == "Disconnect"
    click(panel._connect)

    assert asked(commands) == [("disconnect_camera", ())]


def test_while_open_its_choice_and_settings_are_held(gui):
    """As the backend's are: they say what is open."""
    panel, _ = build(gui, a_project(device=0, camera_connected=True))

    assert panel._device.disabled
    assert all(handle.disabled for handle in panel._settings.values())


def test_it_cannot_be_changed_mid_scan(gui):
    state = a_project(device=0)
    panel, _ = build(gui, state)

    state.scanning = True
    panel.render(state)
    assert panel._device.disabled

    state.scanning = False
    panel.render(state)
    assert not panel._device.disabled


def test_opening_says_so_and_holds_the_dropdown(gui):
    state = a_project(device=0, camera_connected=True, camera_opening=True)
    panel, _ = build(gui, state)

    assert panel._connect.label == "Connecting..."
    assert panel._connect.disabled
    assert panel._device.disabled


def test_closing_says_so_and_holds_the_dropdown(gui):
    """Not green straight away while the camera is still letting go."""
    state = a_project(device=0, camera_closing=True)
    panel, _ = build(gui, state)

    assert panel._connect.label == "Disconnecting..."
    assert panel._connect.disabled
    assert panel._device.disabled


def test_letting_go_of_the_camera_greys_the_preview(gui):
    """The last picture left up looks like a frozen feed."""
    import numpy as np

    state = a_project(device=0, camera_connected=True)
    panel, _ = build(gui, state)
    panel.show_frame(np.full((240, 320, 3), 200, np.uint8))

    state.camera_connected = False
    panel.render(state)

    assert (panel._preview.image == camera_panel.placeholder()).all()


# ------------------------------------------------- a webcam's size and format


def test_a_webcam_shows_its_size_and_format_under_advanced(gui):
    """640x480 and Auto to start, so nobody has to fill them in, or even look."""
    panel, _ = build(gui, a_project(device=0))

    settings = panel._settings
    assert panel._advanced.visible
    assert panel._advanced._impl.props.expand_by_default is False
    assert (
        settings["width"].value,
        settings["height"].value,
        settings["fourcc"].value,
    ) == (640, 480, "Auto")
    assert tuple(settings["fourcc"].options) == ("Auto", "MJPG", "YUYV")


def test_a_stream_hides_them(gui):
    """Its size and format are set wherever it is streamed from."""
    panel, _ = build(gui, a_project(device="http://192.168.1.20:8080/video"))

    assert not panel._advanced.visible


def test_a_redraw_leaves_what_is_being_typed_alone(gui):
    """The project catches up a tick later; writing its older value back fights."""
    state = a_project(device=0)
    panel, _ = build(gui, state)
    width = panel._settings["width"]

    width.value = 1920  # typed, and still on its way to the project
    panel.render(state)

    assert width.value == 1920


def test_a_project_arriving_fills_them_in(gui):
    state = a_project(device=0)
    panel, _ = build(gui, state)

    state.camera = replace(state.camera, width=1920, height=1080, fourcc="MJPG")
    panel.fill(state)

    assert (
        panel._settings["width"].value,
        panel._settings["height"].value,
        panel._settings["fourcc"].value,
    ) == (1920, 1080, "MJPG")


def test_changing_the_size_keeps_it_with_the_project(gui):
    panel, commands = build(gui, a_project(device=0))

    choose(panel, panel._settings["width"], 1920.0)

    (call,) = commands.drain()
    assert describe(call) == "change"
    assert call.keywords == {"width": 1920}


def test_there_is_always_a_picture(gui):
    """A grey panel reads as a camera not open; an absent one reads as broken."""
    panel, _ = build(gui, a_project())

    assert panel._preview is not None


# ------------------------------------------------------------- web stream


def test_a_web_stream_shows_its_address_box(gui):
    state = a_project()
    panel, commands = build(gui, state)
    assert not panel._address.visible

    choose(panel, panel._device, WEB_STREAM)
    assert asked(commands) == [("choose_camera", (STREAM, None))]

    state.camera = state.camera.chose(STREAM)
    assert state.camera.opens() is None, "nothing to open yet"
    panel.render(state)
    assert panel._address.visible


@pytest.mark.parametrize(
    "typed", ["http://192.168.1.20:4747/video", "rtsp://camera.local/stream"]
)
def test_a_whole_address_opens_the_stream(gui, typed):
    panel, commands = build(gui, a_project(device=""))

    choose(panel, panel._address, typed)

    assert asked(commands) == [("choose_camera", (STREAM, typed))]


@pytest.mark.parametrize("typed", ["", "http:", "http://", "webcam", "3"])
def test_an_address_that_is_not_one_yet_is_left_alone(gui, typed):
    """Typed a keystroke at a time; and a camera number is not an address."""
    panel, commands = build(gui, a_project(device=""))

    choose(panel, panel._address, typed)

    assert asked(commands) == []


def test_a_saved_stream_shows_its_address(gui):
    panel, _ = build(gui, a_project(device="http://192.168.1.20:8080/video"))

    assert panel._device.value == WEB_STREAM
    assert panel._address.value == "http://192.168.1.20:8080/video"


def test_choosing_web_stream_again_keeps_the_address():
    """Over to a webcam and back loses nothing typed."""
    camera = CameraConfig(source=STREAM, address="http://192.168.1.20:8080/video")

    camera = camera.chose(WEBCAM, 0).chose(STREAM)

    assert camera.opens() == "http://192.168.1.20:8080/video"


# ---------------------------------------------------------------- warning


def test_no_warning_before_there_are_scans(gui):
    panel, _ = build(gui, a_project())

    assert not panel._warning.visible


def test_once_there_are_scans_it_says_to_keep_the_camera(gui):
    """Every view is solved through one lens; a second camera spoils the map."""
    state = a_project(device=0, scans=[Scan(view_id=0)])
    panel, _ = build(gui, state)

    assert panel._warning.visible
    assert panel._warning.content == camera_panel.SAME_CAMERA_WARNING


def taken(*sizes):
    return [Scan(view_id=i, taken_at=size) for i, size in enumerate(sizes)]


def test_scans_at_another_size_are_warned_about(gui):
    state = a_project(device=0, scans=taken("640x480 MJPG", "1920x1080 Auto"))
    state.camera = replace(state.camera, width=1920, height=1080)

    panel, _ = build(gui, state)

    assert panel._warning.visible
    assert panel._warning.content == camera_panel.OTHER_SIZE_WARNING.format(
        taken="640x480", now="1920x1080"
    )


def test_the_same_size_in_another_format_is_not_warned_about(gui):
    """Only the size moves the picture; MJPG or YUYV, the LEDs land alike."""
    state = a_project(device=0, scans=taken("640x480 MJPG", "640x480 YUYV"))

    panel, _ = build(gui, state)

    assert panel._warning.content == camera_panel.SAME_SIZE_WARNING.format(
        taken="640x480"
    )


@pytest.mark.parametrize(
    "sizes, device",
    [
        (("640x480 Auto",), 0),  # the same
        (("640x480 Auto",), "rtsp://camera.local/stream"),  # a stream has none
    ],
)
def test_otherwise_it_says_which_size_to_keep(gui, sizes, device):
    panel, _ = build(gui, a_project(device=device, scans=taken(*sizes)))

    said = panel._warning.content
    assert said == camera_panel.SAME_SIZE_WARNING.format(taken="640x480")
    assert "640x480" in said


def test_scans_of_unknown_size_only_say_to_keep_the_camera(gui):
    """Taken before sizes were kept, or imported: there's no size to name."""
    panel, _ = build(gui, a_project(device=0, scans=taken("")))

    assert panel._warning.content == camera_panel.SAME_CAMERA_WARNING


# ---------------------------------------------------------------- saving


def test_the_camera_survives_a_save_and_load(tmp_path):
    state = a_project(device=2)
    state.camera = replace(state.camera, exposure=-4, threshold=200)

    save("proj", state.to_json(), tmp_path)
    loaded = MMState()
    loaded.load_json(load("proj", tmp_path))

    assert loaded.camera == state.camera


def test_a_stream_camera_survives_a_save_and_load(tmp_path):
    state = a_project(device="rtsp://camera.local/stream")

    save("streamed", state.to_json(), directory=tmp_path)
    loaded = MMState()
    loaded.load_json(load("streamed", directory=tmp_path))

    assert loaded.camera.opens() == "rtsp://camera.local/stream"


def test_what_is_plugged_in_and_whether_it_is_open_are_not_saved(tmp_path):
    """Both are the session's, not the project's."""
    state = a_project(device=0, camera_connected=True)

    save("proj", state.to_json(), tmp_path)
    loaded = MMState()
    loaded.load_json(load("proj", tmp_path))

    assert loaded.camera_connected is False
    assert loaded.available_cameras == ()


def test_a_project_saved_before_a_camera_was_added_still_loads(tmp_path):
    """Those have a null where the camera goes."""
    save("old", {"name": "old", "camera": None}, tmp_path)

    loaded = MMState()
    loaded.load_json(load("old", tmp_path))

    assert loaded.camera == CameraConfig()


def test_the_preview_is_sent_at_the_size_it_is_shown(gui):
    import numpy as np

    panel, _ = build(gui, a_project())

    panel.show_frame(np.zeros((480, 640, 3), np.uint8))

    assert panel._preview.image.shape[:2] == (240, 320)
