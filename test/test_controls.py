"""Buttons queue work and do nothing else.

Every one of these runs on a viser thread, so anything a control does
directly happens on the wrong thread. The test for that is simply: what
came out of the queue, and did the state stay put.

A queued call keeps the method it will make, so asked() can say what a click
wanted without the control having had to describe it as a value first.
"""

from types import SimpleNamespace

import pytest
import viser

from marimapper.ui.commands import CommandQueue, describe
from marimapper.ui.controls import Controls
from marimapper.database_populator import DEFAULT_CAMERA_MODEL
from marimapper.ui import movement
from marimapper.ui.reconstruction_panel import model_label
from marimapper.ui.sidebar import MarimapperSidebar, project_title
from marimapper.ui.state import MMState, Scan


class FakeButton:
    def __init__(self, label):
        self.label = label
        self.pressed = None

    def on_click(self, handler):
        self.pressed = handler
        return handler


class FakeModal:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def close(self):
        pass


class FakeGui:
    """Just enough of client.gui for the confirmation dialog."""

    def __init__(self):
        self.asked = []
        self.buttons = {}

    def add_modal(self, message):
        self.asked.append(message)
        return FakeModal()

    def add_button(self, label, **_kwargs):
        self.buttons[label] = FakeButton(label)
        return self.buttons[label]

    def add_image(self, *_args, **_kwargs):
        return FakeButton("image")


class FakeClient:
    def __init__(self):
        self.gui = FakeGui()


class Event:
    """What viser hands a callback. A client of None means we wrote it."""

    def __init__(self, client=None, target=None):
        self.client = FakeClient() if client is None else client
        self.target = target


class ServerWrote(Event):
    """viser fires an update when we write a widget; no client did that."""

    def __init__(self):
        self.client = None
        self.target = None


# Everything a control may ask the loop for, part by part. Named here as well
# as on the real parts, so the two can be checked against each other.


class FakeLedBackend:
    def connect(self): ...

    def disconnect(self): ...

    def choose(self, name): ...

    def upload_map(self): ...


class FakeScanning:
    def begin(self): ...

    def stop(self): ...

    def decide(self, view_id, save): ...


class FakePipeline:
    def abort_scan(self): ...


class FakeProjects:
    def save(self): ...

    def load(self, name): ...

    def new(self, name): ...

    def rename(self, old, new): ...

    def delete(self, name): ...


class FakeMapping:
    def reset_transform(self): ...

    def request_reconstruction(self): ...

    def reconstruct_now(self): ...

    def set_auto_reconstruct(self, on): ...

    def set_reconstruct_delay(self, seconds): ...


class FakeConfigure:
    def start(self, client): ...


class FakeApp:
    """The app, as far as a control reaches into it."""

    import_from = None

    def __init__(self):
        self.led_backend = FakeLedBackend()
        self.scanning = FakeScanning()
        self.pipeline = FakePipeline()
        self.projects = FakeProjects()
        self.mapping = FakeMapping()
        self.configure = FakeConfigure()

    def export(self, kind, client): ...

    def browser_arrived(self, client): ...


# each stand-in part, and the real class it stands in for
PARTS = {
    "led_backend": ("marimapper.ui.led_backend", "LedBackend"),
    "scanning": ("marimapper.ui.scanning", "Scanning"),
    "pipeline": ("marimapper.ui.pipeline", "Pipeline"),
    "projects": ("marimapper.ui.projects", "Projects"),
    "mapping": ("marimapper.ui.mapping", "Mapping"),
    "configure": ("marimapper.ui.configure", "Configure"),
}


def asked(commands) -> list:
    """What the queue was asked for: each call by name, and its arguments."""
    return [(describe(call), call.args) for call in commands.drain()]


@pytest.fixture
def parts():
    server = viser.ViserServer(port=0, verbose=False)
    try:
        state = MMState()
        commands = CommandQueue()
        sidebar = MarimapperSidebar(server.gui, state)
        controls = Controls(server, sidebar, state, commands, FakeApp())
        yield SimpleNamespace(
            controls=controls, sidebar=sidebar, state=state, commands=commands
        )
    finally:
        server.stop()


@pytest.fixture
def wired(parts):
    return parts.controls, parts.state, parts.commands


@pytest.fixture
def sidebar(parts):
    """The sidebar the controls are wired to, for what it draws."""
    return parts.sidebar


def test_the_app_has_everything_a_control_can_ask_for():
    """A control naming something the app has not got would only fail on a click."""
    import importlib

    from marimapper.ui.app import MarimapperUI

    for verb in vars(FakeApp):
        if not verb.startswith("_") and callable(vars(FakeApp)[verb]):
            assert callable(getattr(MarimapperUI, verb, None)), verb

    fake = FakeApp()
    for part, (module, name) in PARTS.items():
        real = getattr(importlib.import_module(module), name)
        for verb in vars(type(getattr(fake, part))):
            if not verb.startswith("_"):
                assert callable(getattr(real, verb, None)), f"{name}.{verb}"


def test_connecting_asks_to_connect(wired):
    controls, _state, commands = wired

    controls.toggle_connected(Event())

    assert asked(commands) == [("connect", ())]


def test_connecting_again_asks_to_disconnect(wired):
    controls, state, commands = wired
    state.backend_connected = True

    controls.toggle_connected(Event())

    assert asked(commands) == [("disconnect", ())]


def test_changing_the_backend_only_asks(wired):
    # it builds and removes widgets, which only the loop may do
    controls, state, commands = wired
    state.backend = "FCMega"

    controls.change_backend(Event())

    assert asked(commands) == [("choose", ("FCMega",))]


def test_the_auto_reconstruct_box_only_queues(wired):
    controls, _state, commands = wired

    controls.set_auto_reconstruct(Event(target=type("T", (), {"value": False})()))

    assert asked(commands) == [("set_auto_reconstruct", (False,))]


def test_our_own_write_to_the_auto_reconstruct_box_is_ignored(wired):
    controls, _state, commands = wired

    controls.set_auto_reconstruct(ServerWrote())

    assert asked(commands) == []


@pytest.mark.parametrize("typed, sent", [("0", 0.0), ("1.5", 1.5), (" 3 ", 3.0)])
def test_a_delay_typed_is_queued(wired, typed, sent):
    controls, _state, commands = wired

    controls.set_reconstruct_delay(Event(target=type("T", (), {"value": typed})()))

    assert asked(commands) == [("set_reconstruct_delay", (sent,))]


@pytest.mark.parametrize("typed", ["", "-", "abc", "-1", "inf"])
def test_a_delay_that_is_not_one_yet_is_left_alone(wired, typed):
    controls, _state, commands = wired

    controls.set_reconstruct_delay(Event(target=type("T", (), {"value": typed})()))

    assert asked(commands) == []


def test_reconstruct_now_asks_for_one_whatever_the_setting(wired):
    controls, _state, commands = wired

    controls.reconstruct_now(Event())

    assert asked(commands) == [("reconstruct_now", ())]


def test_changing_the_gap_fill_only_asks_to_rebuild(wired):
    controls, _state, commands = wired

    controls.reconstruct(Event())

    assert asked(commands) == [("request_reconstruction", ())]


@pytest.mark.parametrize(
    "action",
    [
        "toggle_connected",
        "change_backend",
        "reconstruct",
        "toggle_scan",
    ],
)
def test_our_own_writes_are_not_mistaken_for_a_press(wired, action):
    controls, _state, commands = wired

    getattr(controls, action)(ServerWrote())

    assert asked(commands) == []


def test_scanning_starts_without_asking(wired):
    controls, _state, commands = wired
    event = Event()

    controls.toggle_scan(event)

    assert asked(commands) == [("begin", ())]
    assert event.client.gui.asked == [], "it asked before scanning"


def test_stopping_asks_first_then_stops(wired):
    controls, state, commands = wired
    state.scan_stage = "running"
    event = Event()

    controls.toggle_scan(event)
    assert asked(commands) == []

    event.client.gui.buttons["Yes"].pressed(None)
    assert asked(commands) == [("stop", ())]


def test_the_splash_only_appears_without_a_project(wired):
    controls, state, _commands = wired
    state.name = "already open"

    # None has no .gui, so reaching the dialog at all would raise
    controls.client_arrived(None)


def test_a_queued_call_still_says_what_it_will_do(wired):
    """Otherwise the loop could only log that something unreadable failed."""
    controls, _state, commands = wired
    controls.change_backend(Event())

    (call,) = commands.drain()

    assert describe(call) == "choose"


# --------------------------------------------------- the progress strip


# ------------------------------------------ the strip follows the range box


def test_typing_a_range_redraws_the_strip(wired, sidebar):
    controls, state, _commands = wired
    progress = sidebar.scan_control.scan_progress

    state.scan_range = "0-100,200-300"
    sidebar.render(state)

    assert progress.leds == list(range(0, 101)) + list(range(200, 301))
    assert _strip(progress).shape[0] == 301


def test_a_half_typed_range_draws_nothing_rather_than_complaining(wired, sidebar):
    controls, state, _commands = wired
    progress = sidebar.scan_control.scan_progress
    state.scan_range = "0-10"
    sidebar.render(state)

    state.scan_range = "0-"  # on the way to 0-600
    sidebar.render(state)

    assert progress.leds == []


def test_a_running_scan_keeps_its_own_strip(wired, sidebar):
    """A scan clamped to the LEDs that exist shouldn't be redrawn from the box."""
    from marimapper.ui.capture import Capture

    controls, state, _commands = wired
    progress = sidebar.scan_control.scan_progress
    state.scan_range = "0-600"
    state.scan_stage = "running"
    capture = Capture(view_id=0, name="now", led_ids=[0, 1, 2])  # all it had
    capture.detected(1, (0.5, 0.5))

    sidebar.render(state, capture=capture)

    assert progress.leds == [0, 1, 2]
    assert progress.data == {1: True}


def test_the_strip_is_grey_again_once_a_scan_ends(wired, sidebar):
    from marimapper.ui.capture import Capture

    controls, state, _commands = wired
    progress = sidebar.scan_control.scan_progress
    state.scan_range = "0-2"
    capture = Capture(view_id=0, name="now", led_ids=[0, 1, 2])
    capture.detected(1, (0.5, 0.5))
    sidebar.render(state, capture=capture)
    assert progress.data == {1: True}

    sidebar.render(state)  # the scan has gone

    assert progress.leds == [0, 1, 2]
    assert progress.data == {}


def test_retyping_the_range_drops_results_outside_it(wired, sidebar):
    controls, state, _commands = wired
    progress = sidebar.scan_control.scan_progress
    progress.sweep([0, 1, 2], {2: True})

    state.scan_range = "0-1"
    sidebar.render(state)

    assert progress.data == {}


def _strip(progress):
    """The strip as it was drawn, one row, before it was stretched to 640."""
    return progress.drawn


def test_resetting_the_transform_asks_the_loop(wired):
    controls, _state, commands = wired

    controls.reset_transform(Event())

    assert asked(commands) == [("reset_transform", ())]


def test_the_reset_button_is_connected_to_something(wired, sidebar):
    """A button nobody subscribed to still passes every test that calls the
    method behind it. This is the one that fails."""
    controls, _state, _commands = wired

    assert sidebar.reconstruction.reset_transform_button._impl.update_cb


def test_the_server_writing_the_button_is_not_a_click(wired):
    controls, _state, commands = wired

    controls.reset_transform(ServerWrote())

    assert asked(commands) == []


def test_there_is_nothing_to_reset_until_the_map_has_moved(wired, sidebar):
    from marimapper.ui.transform import Transform

    controls, state, _commands = wired

    sidebar.render(state, configuring=False)
    assert sidebar.reconstruction.reset_transform_button.disabled is True

    state.map_transform = Transform(position=(1.0, 0.0, 0.0))
    sidebar.render(state, configuring=False)
    assert sidebar.reconstruction.reset_transform_button.disabled is False


# ------------------------------------- the reconstruction and scan settings


def test_the_camera_model_is_a_project_setting(wired, sidebar):
    """It changes the map, so it belongs to the project rather than the run."""
    from marimapper.database_populator import CAMERA_MODELS

    controls, state, _commands = wired

    assert state.camera_model in CAMERA_MODELS
    assert len(sidebar.reconstruction.camera_model_dropdown.options) == len(
        CAMERA_MODELS
    )

    state.camera_model = "OPENCV"
    sidebar.render(state, configuring=False)

    assert sidebar.reconstruction.camera_model_dropdown.value == "Medium"


def test_the_default_camera_model_says_so(wired, sidebar):

    controls, state, _commands = wired
    state.camera_model = DEFAULT_CAMERA_MODEL
    sidebar.render(state, configuring=False)

    assert tuple(sidebar.reconstruction.camera_model_dropdown.options) == (
        "None (default)",
        "Low",
        "Medium",
        "High",
    )
    assert sidebar.reconstruction.camera_model_dropdown.value == model_label(
        DEFAULT_CAMERA_MODEL
    )


def test_picking_the_default_keeps_the_model_s_own_name(wired, sidebar):
    """The project file and colmap want SIMPLE_PINHOLE, not the label."""
    controls, state, _commands = wired
    state.camera_model = "OPENCV"

    typed_into(sidebar.reconstruction.camera_model_dropdown, "None (default)")

    assert state.camera_model == "SIMPLE_PINHOLE"


def test_each_camera_model_is_named_for_how_much_distortion_it_corrects():
    """In colmap's order, simplest first: 0, 1, 4 and 8 distortion values."""
    from marimapper.database_populator import CAMERA_MODELS
    from marimapper.ui.reconstruction_panel import model_from, model_label

    assert [
        model_label(model).removesuffix(" (default)") for model in CAMERA_MODELS
    ] == [
        "None",
        "Low",
        "Medium",
        "High",
    ]
    assert [model_from(model_label(model)) for model in CAMERA_MODELS] == list(
        CAMERA_MODELS
    )


def test_a_model_without_a_level_shows_its_own_name():
    """A hand-edited project file can name another of colmap's models."""
    from marimapper.ui.reconstruction_panel import model_from, model_label

    assert model_label("OPENCV_FISHEYE") == "OPENCV_FISHEYE"
    assert model_from("OPENCV_FISHEYE") == "OPENCV_FISHEYE"


def typed_into(handle, value, by_a_client=True):
    """A widget changed by somebody, which is what bind() listens for.

    by_a_client=False is render() writing it back out, which viser reports
    the same way but with no client on the event.
    """
    handle.value = value
    event = Event(target=handle) if by_a_client else ServerWrote()
    event.target = handle

    for update in handle._impl.update_cb:
        update(event)


def test_picking_a_camera_model_writes_it_to_the_state(wired, sidebar):
    controls, state, _commands = wired

    typed_into(sidebar.reconstruction.camera_model_dropdown, "High")

    assert state.camera_model == "FULL_OPENCV"


def test_picking_a_gap_shape_writes_it_to_the_state(wired, sidebar):
    controls, state, _commands = wired
    dropdown = sidebar.reconstruction.gap_shape_dropdown

    assert tuple(dropdown.options) == ("Straight", "Curved")
    typed_into(dropdown, "Curved")

    assert state.gap_shape == "curved"


def test_unticking_fill_gaps_writes_it_to_the_state(wired, sidebar):
    controls, state, _commands = wired

    typed_into(sidebar.reconstruction.gap_filling_checkbox, False)

    assert state.gap_filling is False


def test_the_server_writing_the_dropdown_is_not_somebody_picking(wired, sidebar):
    """render() writes it every tick; that must not count as a change."""
    controls, state, _commands = wired
    state.camera_model = "OPENCV"

    typed_into(sidebar.reconstruction.camera_model_dropdown, "High", by_a_client=False)

    assert state.camera_model == "OPENCV"


def test_movement_checking_is_a_project_setting(wired, sidebar):
    controls, state, _commands = wired

    assert state.check_movement is True
    assert sidebar.scan_control.check_movement_dropdown.value == movement.label(
        True, state.movement_tolerance
    )

    state.check_movement = False
    sidebar.render(state, configuring=False)

    assert sidebar.scan_control.check_movement_dropdown.value == movement.OFF


def test_the_movement_check_shows_the_projects_tolerance(wired, sidebar):
    controls, state, _commands = wired

    state.movement_tolerance = 0.02
    sidebar.render(state, configuring=False)

    assert sidebar.scan_control.check_movement_dropdown.value == movement.label(
        True, 0.02
    )


def test_a_tolerance_none_of_the_levels_is_offered_too(wired, sidebar):
    """A project file edited by hand still shows what it holds."""
    controls, state, _commands = wired

    state.movement_tolerance = 0.03
    sidebar.render(state, configuring=False)

    assert sidebar.scan_control.check_movement_dropdown.value == "3%"
    assert sidebar.scan_control.check_movement_dropdown.options[-1] == "3%"


def test_movement_checking_is_fixed_while_a_scan_runs(wired, sidebar):
    """The scan read it as it started; a change now would do nothing."""
    controls, state, _commands = wired

    state.scan_stage = "running"
    sidebar.render(state, configuring=False)
    assert sidebar.scan_control.check_movement_dropdown.disabled is True

    state.scan_stage = "not scanning"
    sidebar.render(state, configuring=False)
    assert sidebar.scan_control.check_movement_dropdown.disabled is False


def test_turning_movement_checking_off_writes_it_to_the_state(wired, sidebar):
    """And keeps the tolerance, for when it is turned back on."""
    controls, state, _commands = wired
    state.movement_tolerance = 0.02

    typed_into(sidebar.scan_control.check_movement_dropdown, "Off")

    assert state.check_movement is False
    assert state.movement_tolerance == 0.02


def test_picking_a_tolerance_turns_movement_checking_on(wired, sidebar):
    controls, state, _commands = wired
    state.check_movement = False

    typed_into(sidebar.scan_control.check_movement_dropdown, "Very loose (4%)")

    assert state.check_movement is True
    assert state.movement_tolerance == 0.04


def test_writing_the_movement_check_back_out_changes_nothing(wired, sidebar):
    controls, state, _commands = wired

    typed_into(sidebar.scan_control.check_movement_dropdown, "Off", by_a_client=False)

    assert state.check_movement is True


def test_the_scans_have_a_tab_of_their_own(wired, sidebar):
    """They were a folder in Reconstruction, below the statistics, where a
    dozen of them pushed everything else off the bottom."""
    controls, _state, _commands = wired

    # Capture, Scans, Reconstruction, Fixtures, File. viser does not hand back a tab's
    # label, so the count is as close as this gets to naming them.
    assert len(sidebar.tabs._tab_handles) == 5
    assert sidebar.scans_tab is not None


def test_the_spacing_error_box_asks_to_rebuild_like_the_gap_fill(wired, sidebar):
    """Rebuilt now with auto-reconstruct on, or when somebody asks."""
    controls, _state, _commands = wired

    for box in (
        sidebar.reconstruction.gap_fill_number,
        sidebar.reconstruction.spacing_error_number,
    ):
        assert controls.reconstruct in box._impl.update_cb, box.label


def test_the_upload_button_only_queues(wired):
    controls, _state, commands = wired

    controls.upload_map(Event())

    assert asked(commands) == [("upload_map", ())]


# ------------------------------------- the strip, one LED at a time


def test_the_sidebar_draws_the_reconstruction_strip(wired, sidebar):
    """One drawing path: the strip comes with sidebar.render, not beside it."""
    _controls, state, _commands = wired
    strip = sidebar.reconstruction.status_strip
    assert strip.image.visible is False

    state.scans = [Scan(view_id=0, detections=[])]
    sidebar.render(state)  # no map yet

    assert strip.image.visible is True


def test_the_project_name_is_a_heading(wired, sidebar):
    _controls, state, _commands = wired

    state.name = "cylinder"
    sidebar.render(state)
    assert sidebar.project_name_text.content == project_title("cylinder")
    assert "cylinder" in project_title("cylinder")
