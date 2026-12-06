"""The Configure dialogue: what it puts in front of someone, and what it does.

Built in the browser that asked for it rather than on the server, like the
project dialogs, so these drive it with a stand-in for one client.
"""

import pytest

from marimapper.ui.commands import CommandQueue, describe
from marimapper.ui.configure import Configure, exposure_settable
from marimapper.ui.state import MMState


@pytest.fixture(autouse=True)
def an_os_that_sets_exposure(monkeypatch):
    """Exposure as Windows and Linux have it, even on the macOS runner."""
    monkeypatch.setattr("marimapper.ui.configure.exposure_settable", lambda: True)


class FakeHandle:
    def __init__(self, label, value=None):
        self.label = label
        self.value = value
        self.pressed = None
        self.updated = None

    def on_click(self, handler):
        self.pressed = handler
        return handler

    def on_update(self, handler):
        self.updated = handler
        return handler


class FakeModal:
    def __init__(self, title):
        self.title = title
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def close(self):
        self.closed = True


class FakeGui:
    def __init__(self):
        self.modals = []
        self.handles = {}

    def add_modal(self, title):
        modal = FakeModal(title)
        self.modals.append(modal)
        return modal

    def _handle(self, label, value=None):
        self.handles[label] = FakeHandle(label, value)
        return self.handles[label]

    def add_image(self, image, label=None):
        return self._handle(label or "image")

    def add_number(self, label, value, **_kwargs):
        return self._handle(label, value)

    def add_slider(self, label, low, high, step, value, disabled=False, **_kwargs):
        handle = self._handle(label, value)
        handle.disabled = disabled
        handle.range = (low, high)
        return handle

    def add_checkbox(self, label, value, **_kwargs):
        return self._handle(label, value)

    def add_folder(self, title, **_kwargs):
        self.folders = getattr(self, "folders", []) + [title]
        return FakeModal(title)

    def add_text(self, label, value, **_kwargs):
        return self._handle(label, value)

    def add_markdown(self, content, **_kwargs):
        self.notes = getattr(self, "notes", []) + [content]
        return FakeHandle("markdown", content)

    def add_button(self, label, **_kwargs):
        return self._handle(label)


class FakeClient:
    made = 0

    def __init__(self):
        FakeClient.made += 1
        self.client_id = FakeClient.made  # each browser its own, as viser's are
        self.gui = FakeGui()


class FakeApp:
    """Only what the dialogue reaches for."""

    def __init__(self):
        self.commands = CommandQueue()


@pytest.fixture
def opened():
    app = FakeApp()
    client = FakeClient()
    state = MMState()
    state.test_led = 7
    dialogue = Configure(app)
    dialogue.open(client, state)
    return dialogue, client, app, state


def asked(app) -> list:
    return [(describe(call), call.args) for call in app.commands.drain()]


def press(client, label):
    client.gui.handles[label].pressed(None)


def change(client, label, value):
    handle = client.gui.handles[label]
    handle.value = value
    handle.updated(type("E", (), {"client": client, "target": handle})())


# ------------------------------------------------------------ what it shows


def test_it_offers_a_picture_and_the_two_settings(opened):
    _dialogue, client, _app, _state = opened

    assert "Camera" in client.gui.handles
    assert "LED" in client.gui.handles
    assert "Exposure (ms)" in client.gui.handles
    assert "Threshold" in client.gui.handles
    assert "Done" in client.gui.handles
    assert "Cancel" in client.gui.handles


def test_the_picture_is_bigger_than_the_sidebars(opened):
    """The whole reason it is a dialogue and not a panel."""
    from marimapper.ui import camera_panel, configure

    assert configure.PREVIEW_SIZE > camera_panel.PREVIEW_SIZE


def test_it_starts_on_the_led_the_project_last_used(opened):
    _dialogue, client, _app, _state = opened

    assert client.gui.handles["LED"].value == 7


def test_opening_it_twice_does_not_stack_modals(opened):
    dialogue, client, _app, state = opened

    dialogue.open(client, state)

    assert len(client.gui.modals) == 1


def test_a_dialogue_without_a_client_is_not_built():
    """Our own writes have no client; only a press does."""
    dialogue = Configure(FakeApp())

    dialogue.open(None, MMState())

    assert dialogue.is_open() is False


# ----------------------------------------------------------- what it queues


def test_every_control_only_queues(opened):
    _dialogue, client, app, _state = opened

    change(client, "LED", 12)
    change(client, "Exposure (ms)", "16")
    change(client, "Threshold", 200)
    press(client, "Done")
    press(client, "Cancel")

    assert asked(app) == [
        ("set_led", (12,)),
        ("set_exposure", (16.0,)),
        ("set_threshold", (200,)),
        ("done", ()),
        ("cancel", ()),
    ]


# ------------------------------------------------------------- exposure


def test_exposure_is_typed_starting_from_the_saved_value():
    app, client, state = FakeApp(), FakeClient(), MMState()
    state.camera.exposure_ms = 0.5
    Configure(app).open(client, state)

    assert client.gui.handles["Exposure (ms)"].value == "0.5"


def test_an_exposure_never_chosen_starts_empty():
    app, client, state = FakeApp(), FakeClient(), MMState()
    assert state.camera.exposure_ms is None

    Configure(app).open(client, state)

    assert client.gui.handles["Exposure (ms)"].value == ""


def test_it_opens_with_how_to_use_it(opened):
    """First thing in the window, before the picture it explains."""
    _dialogue, client, _app, _state = opened

    from marimapper.ui.configure import HOW_TO_NOTE

    assert client.gui.notes[0] == HOW_TO_NOTE
    for step in ("LED", "Exposure", "Threshold"):
        assert f"**{step}**" in HOW_TO_NOTE


def test_it_says_what_range_exposure_might_be(opened):
    _dialogue, client, _app, _state = opened

    from marimapper.ui.configure import EXPOSURE_NOTE

    assert client.gui.notes[1] == EXPOSURE_NOTE
    assert "milliseconds" in EXPOSURE_NOTE


@pytest.mark.parametrize(
    "platform, settable",
    [("win32", True), ("linux", True), ("darwin", False), ("freebsd14", True)],
)
def test_only_macos_cant_set_exposure(platform, settable):
    # the real one, imported before the autouse fixture stands one in
    assert exposure_settable(platform) is settable


def test_macos_gets_its_own_note_not_a_box(monkeypatch):
    """Not the units for other OSes, for a box that would change nothing."""
    from marimapper.ui.configure import MAC_EXPOSURE_NOTE

    monkeypatch.setattr("marimapper.ui.configure.exposure_settable", lambda: False)
    app, client, state = FakeApp(), FakeClient(), MMState()

    Configure(app).open(client, state)

    assert "Exposure (ms)" not in client.gui.handles
    assert client.gui.notes[1] == MAC_EXPOSURE_NOTE
    assert "macOS" in MAC_EXPOSURE_NOTE
    assert "Threshold" in client.gui.handles, "threshold still works"
    assert "Focus and gain" in client.gui.folders, "only exposure is missing"


def test_it_says_what_focus_and_gain_usually_take(opened):
    from marimapper.ui.configure import FOCUS_AND_GAIN_NOTE

    _dialogue, client, _app, _state = opened

    assert FOCUS_AND_GAIN_NOTE in client.gui.notes
    assert "0 to 255" in FOCUS_AND_GAIN_NOTE


@pytest.mark.parametrize(
    "typed, sent", [("1", 1.0), ("0.25", 0.25), (" 33.3 ", 33.3), ("1000", 1000.0)]
)
def test_any_positive_number_of_milliseconds_goes_through(opened, typed, sent):
    _dialogue, client, app, _state = opened

    change(client, "Exposure (ms)", typed)

    assert asked(app) == [("set_exposure", (sent,))]


@pytest.mark.parametrize("typed", ["", ".", "abc", "0", "0.", "-1", "nan", "inf"])
def test_something_that_is_not_an_exposure_yet_is_left_alone(opened, typed):
    """Typed a keystroke at a time: "0." is on the way to "0.5". And no
    camera can look for no time, or less."""
    _dialogue, client, app, _state = opened

    change(client, "Exposure (ms)", typed)

    assert asked(app) == []


# --------------------------------------------------------- opening, closing


def test_closing_takes_the_modal_down(opened):
    dialogue, client, _app, _state = opened

    dialogue.close()

    assert client.gui.modals[0].closed is True
    assert dialogue.is_open() is False


def test_closing_twice_over_is_harmless(opened):
    dialogue, _client, _app, _state = opened
    dialogue.close()

    dialogue.close()

    assert dialogue.is_open() is False


def test_frames_reach_the_picture_while_it_is_open(opened):
    dialogue, client, _app, _state = opened

    dialogue.show_frame("a frame")

    assert client.gui.handles["Camera"].image == "a frame"


def test_frames_are_dropped_once_it_has_closed(opened):
    """The loop keeps sending them; there is nothing to put them in."""
    dialogue, _client, _app, _state = opened
    dialogue.close()

    dialogue.show_frame("a frame")


def test_a_camera_that_ignores_exposure_gets_a_note_not_a_box():
    """A box that changes nothing reads as one that is broken."""
    app, client, state = FakeApp(), FakeClient(), MMState()
    state.camera_controls_exposure = False

    Configure(app).open(client, state)

    assert "Exposure (ms)" not in client.gui.handles
    _how_to, note = client.gui.notes
    assert "doesn't let its exposure be set" in note
    assert "Threshold" in client.gui.handles, "threshold still works"


# ------------------------------------------------------- focus and gain


def test_focus_and_gain_are_folded_away_starting_from_the_project(opened):
    _dialogue, client, _app, state = opened

    assert "Focus and gain" in client.gui.folders
    assert client.gui.handles["Autofocus"].value is False
    assert client.gui.handles["Focus"].value == state.camera.focus == 0
    assert client.gui.handles["Gain"].value == state.camera.gain == 0
    assert client.gui.handles["Focus"].disabled is False


def test_focus_greys_out_while_the_camera_focuses_itself(opened):
    """Drawn from the state by render, as every widget is, not from the verb."""
    from dataclasses import replace

    dialogue, client, _app, state = opened

    state.camera = replace(state.camera, autofocus=True)
    dialogue.render(state)
    assert client.gui.handles["Focus"].disabled is True

    state.camera = replace(state.camera, autofocus=False)
    dialogue.render(state)
    assert client.gui.handles["Focus"].disabled is False


def test_focus_and_gain_only_queue(opened):
    _dialogue, client, app, _state = opened

    change(client, "Autofocus", True)
    change(client, "Focus", 40)
    change(client, "Gain", 12)

    assert asked(app) == [
        ("set_autofocus", (True,)),
        ("set_focus", (40,)),
        ("set_gain", (12,)),
    ]


def test_a_stream_gets_no_focus_or_gain():
    app = FakeApp()
    client = FakeClient()
    state = MMState()
    state.camera_controls_exposure = False
    Configure(app).open(client, state)

    assert "Focus" not in client.gui.handles
    assert "Gain" not in client.gui.handles
