"""A scan's life on its own: no viser, no hardware, a stand-in for the app."""

from types import SimpleNamespace

import pytest

from marimapper import sound
from marimapper.ui.capture import Capture, Stage
from marimapper.events import PipelineError, ScanFailed, ScanFinished
from marimapper.ui.scanning import Scanning
from marimapper.ui.state import MMState, Scan


class App:
    """Only what Scanning reaches back to the app for."""

    def __init__(self):
        self.state = MMState()
        self.state.name = "proj"
        # everything up and configured, as the Start Scan button needs
        self.state.backend_connected = True
        self.state.camera_connected = True
        self.state.camera.prepared = True
        self.said, self.told, self.saved, self.rebuilt = [], [], 0, 0
        self.checked = []
        self.pipeline = SimpleNamespace(
            scanning=lambda: False,
            connected=lambda: True,
            start_scan=lambda *a, **k: None,
        )
        self.cameras = SimpleNamespace(live=lambda: True)
        self.server = SimpleNamespace(get_clients=lambda: {})
        self.commands = None

        self.projects = SimpleNamespace(save=self._saved)
        self.mapping = SimpleNamespace(
            request_reconstruction=self._rebuilt, check_placed=self.checked.append
        )

    def say(self, message, error=False):
        self.said.append(message)

    def tell(self, message):
        self.told.append(message)

    def _saved(self):
        self.saved += 1

    def _rebuilt(self):
        self.rebuilt += 1


@pytest.fixture
def scanning():
    return Scanning(App())


def test_starting_puts_a_scan_in_flight(scanning):
    scanning._state.scan_range = "0-3"

    scanning.begin()

    assert scanning.capture.led_ids == [0, 1, 2, 3]
    assert scanning._state.scanning is True


def test_a_scan_waiting_on_an_answer_blocks_the_next(scanning):
    scanning.capture = Capture(view_id=0, name="x", led_ids=[0])
    scanning.capture.detected(0, (0.5, 0.5))
    scanning.ask_about(ScanFinished(0, kept=True, stopped=True))

    with pytest.raises(PipelineError, match="last scan"):
        scanning.begin()


def test_the_scan_in_flight_is_named_and_drawn_from_its_capture(scanning):
    scanning.capture = Capture(view_id=4, name="06 Nov 14:03:22", led_ids=[0])
    scanning.detected(0, (0.25, 0.5))

    assert scanning.name(4) == "06 Nov 14:03:22"
    assert scanning.points(4) == [(0.25, 0.5)]
    assert scanning.capturing() == 4


def test_kept_it_joins_the_project_saved_and_rebuilt(scanning):
    scanning.capture = Capture(view_id=0, name="x", led_ids=[0, 1])
    scanning.detected(0, (0.1, 0.1))

    scanning.finished(ScanFinished(view_id=0, kept=True))

    assert [scan.view_id for scan in scanning._state.scans] == [0]
    assert scanning._app.saved == 1, "kept, but not written out at once"
    assert scanning._app.rebuilt == 1
    assert scanning.capture is None
    assert scanning._app.checked == [0], "nobody will say if its camera isn't placed"


def test_a_complete_scan_says_how_many_it_found(scanning):
    scanning.capture = Capture(view_id=0, name="x", led_ids=[0, 1, 2])
    scanning.detected(0, (0.1, 0.1))
    scanning.detected(2, (0.2, 0.2))

    scanning.finished(ScanFinished(view_id=0, kept=True))

    assert scanning._app.said == ["Scan complete: x found 2 of 3 LEDs."]


def test_a_stopped_scan_kept_says_what_it_saved(scanning):
    a_scan_waiting_on_an_answer(scanning)

    scanning.decide(0, save=True)

    assert scanning._app.said == ["Saved x, with 1 LEDs."]


def test_finding_nothing_is_let_go_and_waits_for_ok(scanning):
    """A toast is easy to miss while looking at the LEDs."""
    scanning.capture = Capture(view_id=0, name="x", led_ids=[0])

    scanning.finished(ScanFinished(view_id=0, kept=False))

    assert scanning.capture is None
    assert scanning._state.scans == []
    assert scanning._app.said == []
    assert scanning._app.told == [
        "x found nothing, so was discarded. Check that the LEDs are in view "
        "and that Configure picks them out."
    ]


def test_a_scan_that_fails_waits_for_ok(scanning):
    from marimapper.events import ScanFailed

    scanning.capture = Capture(view_id=0, name="x", led_ids=[0])
    scanning._state.scan_stage = "running"

    scanning.failed(ScanFailed("An LED was visible before the scan started."))

    assert scanning._state.scanning is False
    assert scanning._app.told == ["An LED was visible before the scan started."]


def test_the_hardware_going_leaves_an_undecided_scan_alone(scanning):
    scanning.capture = Capture(view_id=0, name="x", led_ids=[0])
    scanning._hold(stopped=True, question="?")

    scanning.abandon_running()

    assert scanning.capture is not None


def test_a_kept_scan_s_name_comes_from_the_project(scanning):
    scanning._state.scans = [Scan(view_id=2, label="front")]

    assert scanning.name(2) == "front"


# ---------------------------------------------------- what start refuses


def test_a_range_that_is_not_one_says_so(scanning):
    scanning._state.scan_range = "0-banana"

    with pytest.raises(PipelineError):
        scanning.begin()

    assert scanning.capture is None


def test_a_range_scans_exactly_the_leds_typed(scanning):
    """Whether the controller has them is down to whoever typed them."""
    scanning._state.scan_range = "20-30"

    scanning.begin()

    assert scanning.capture.led_ids == list(range(20, 31))


def test_a_range_on_the_strip_scans_exactly_those_leds(scanning):
    scanning._state.scan_range = "5-9"

    scanning.begin()

    assert scanning.capture.led_ids == [5, 6, 7, 8, 9]


# --------------------------- the session's flag follows the capture, always


def a_scan_waiting_on_an_answer(scanning):
    scanning.capture = Capture(view_id=0, name="x", led_ids=[0, 1])
    scanning.capture.detected(0, (0.5, 0.5))
    scanning.ask_about(ScanFinished(0, kept=True, stopped=True))


def test_asking_about_a_scan_says_so_to_the_session(scanning):
    a_scan_waiting_on_an_answer(scanning)

    assert scanning._state.scan_undecided is True
    assert scanning._state.mid_scan() is True


def test_letting_go_of_a_waiting_scan_clears_it_however_it_goes(scanning):
    """Not only through stop_asking: dropping the capture is enough."""
    a_scan_waiting_on_an_answer(scanning)

    scanning.let_go()

    assert scanning._state.scan_undecided is False
    assert scanning._state.why_not_scan() != "Save or discard the last scan first"


@pytest.mark.parametrize("save", [True, False])
def test_either_answer_clears_it(scanning, save):
    a_scan_waiting_on_an_answer(scanning)

    scanning.decide(0, save)

    assert scanning._state.scan_undecided is False


def test_the_session_s_stage_follows_the_capture_at_once(scanning):
    """One source, one copy, written as the stage moves: not a tick later,
    when a Load queued behind Start Scan would already have run."""
    state = scanning._state
    scanning._app.pipeline.abort_scan = lambda: None
    state.scan_range = "0-3"

    scanning.begin()
    assert (state.scanning, state.scan_stopping, state.mid_scan()) == (
        True,
        False,
        True,
    )

    scanning.detected(0, (0.5, 0.5))
    scanning.stop()
    assert (state.scanning, state.scan_stopping) == (True, True)
    assert scanning.capture.stopping

    scanning.finished(ScanFinished(scanning.capture.view_id, kept=True, stopped=True))
    assert (state.scanning, state.scan_undecided) == (False, True)

    scanning.decide(scanning.capture.view_id, save=False)
    assert (state.scanning, state.scan_undecided, state.mid_scan()) == (
        False,
        False,
        False,
    )


def test_a_moved_scan_whose_led_was_lost_asks_in_a_sentence_each(scanning):
    scanning.capture = Capture(view_id=0, name="x", led_ids=[0, 1])
    scanning.detected(0, (0.5, 0.5))

    scanning.finished(ScanFinished(0, kept=True, moved=True, moved_by=None))

    assert "moved. Save it anyway?" in scanning.capture.question


# ------------------------------------------------------------------ the sound at the end


@pytest.fixture
def rung(monkeypatch):
    calls = []
    monkeypatch.setattr(sound, "scan_ended", calls.append)
    return calls


def a_scan_found(scanning, found: int):
    scanning.capture = Capture(view_id=0, name="x", led_ids=[0, 1, 2])
    for led in range(found):
        scanning.detected(led, (0.1, 0.1))


def test_a_scan_that_found_leds_rings_high(scanning, rung):
    a_scan_found(scanning, found=2)

    scanning.finished(ScanFinished(view_id=0, kept=True))

    assert rung == [True]


def test_a_scan_that_found_nothing_rings_low(scanning, rung):
    a_scan_found(scanning, found=0)

    scanning.finished(ScanFinished(view_id=0, kept=False))

    assert rung == [False]


def test_stopping_it_yourself_is_quiet(scanning, rung):
    a_scan_found(scanning, found=1)
    scanning.capture.stage = Stage.STOPPING

    scanning.finished(ScanFinished(view_id=0, kept=True, stopped=True))

    assert rung == []


def test_a_scan_the_hardware_cut_short_rings_low(scanning, rung):
    a_scan_found(scanning, found=1)

    scanning.failed(ScanFailed("the LEDs stopped answering"))

    assert rung == [False]


def test_the_sound_can_be_turned_off(scanning, rung):
    scanning._state.scan_sound = False
    a_scan_found(scanning, found=2)

    scanning.finished(ScanFinished(view_id=0, kept=True))

    assert rung == []


def test_the_sound_is_on_by_default():
    from marimapper.ui.state import MMState

    assert MMState().scan_sound is True
