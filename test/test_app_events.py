"""The handlers the loop runs on its way through an ordinary scan.

These are the paths no other test reaches: they happen once a scan has
really been saved, or once hardware has really been opened, so a test that
faked either away would not have run the line that mattered. Both held an
undefined name for weeks without a single test noticing.
"""

import io
import json
import threading
import time
import zipfile
from types import SimpleNamespace
from functools import partial

import pytest

import numpy as np
import viser

from marimapper.ui import exports, jobs, project
from marimapper.ui.jobs import Busy
from marimapper.ui.transform import Transform
from marimapper.ui.commands import describe, wants_the_camera
from marimapper.events import (
    Detected,
    PipelineError,
    Reconstructed,
    ScanFinished,
)
from marimapper.ui.state import (
    NO_CAMERA,
    WEBCAM,
    CameraConfig,
    Detection,
    MMState,
    Scan,
)
from marimapper.led import MAX_LED_ID, LEDInfo, LedMap, View
from marimapper.ui.ui_style import SCAN_LABELS


def placed_led(led_id: int) -> LedMap:
    """A map of one LED, facing +z."""
    return LedMap.of({led_id: (1.0, 1.0, 1.0)}, normals={led_id: (0.0, 0.0, 1.0)})


# a driver's own map download, as its Download Map button asks for it
PIXELBLAZE = "Pixelblaze map"


def capturing(app, view_id=0, leds="0-10", **more):
    """Put a scan in flight, as Start Scan would, without any hardware."""
    from marimapper.ui import ranges
    from marimapper.ui.capture import Capture

    app.scanning.capture = Capture(
        view_id=view_id, name="06 Nov 14:03:22", led_ids=ranges.parse(leds), **more
    )
    return app.capture


def test_a_kept_scan_carries_what_it_saw(app):
    capturing(app, leds="0-2")
    app.handle(Detected(0, found=True, view_id=0, point=(0.25, 0.5)))
    app.handle(Detected(1, found=False))
    app.handle(Detected(2, found=True, view_id=0, point=(0.75, 0.5)))

    app.handle(ScanFinished(view_id=0, kept=True))

    (scan,) = app.state.scans
    assert [(d.led_id, d.u, d.v) for d in scan.detections] == [
        (0, 0.25, 0.5),
        (2, 0.75, 0.5),
    ]


def test_a_kept_scan_remembers_which_leds_it_swept(app):
    """What was swept and what was seen are different questions."""
    capturing(app, leds="0-100,200")
    app.handle(Detected(0, found=True, view_id=0, point=(0.1, 0.2)))

    app.handle(ScanFinished(view_id=0, kept=True))

    assert app.state.scans[0].scan_range == "0-100,200"


# ------------------------------- stopped or moved: whoever is scanning says


@pytest.fixture
def questions(app, monkeypatch):
    """Every browser a save-or-discard question was put to."""
    from marimapper.ui import dialogs

    asked = []

    class Modal:
        closed = False

        def close(self):
            self.closed = True

    def ask(client, commands, app, view_id, question):
        asked.append((client, view_id, question, Modal()))
        return asked[-1][3]

    monkeypatch.setattr(dialogs, "ask_to_keep_a_scan", ask)
    return asked


class Tab:
    """A browser tab, known by its id as viser's are."""

    def __init__(self, client_id):
        from test_configure import FakeGui

        self.client_id = client_id
        self.gui = FakeGui()
        self.notices = []

    def add_notification(self, message, **_kwargs):
        self.notices.append(message)

    def __eq__(self, other):
        return getattr(other, "client_id", other) == self.client_id

    def __hash__(self):
        return hash(self.client_id)


def a_scan_that_ended(app, **how):
    capturing(app, leds="0-100")
    app.handle(Detected(0, found=True, view_id=0, point=(0.1, 0.2)))
    app.handle(Detected(1, found=False))
    app.handle(Detected(2, found=True, view_id=0, point=(0.3, 0.4)))
    app.handle(ScanFinished(view_id=0, kept=True, **how))


@pytest.mark.parametrize("how", [{"stopped": True}, {"moved": True}])
def test_a_stopped_or_moved_scan_waits_to_be_asked_about(app, questions, how):
    a_scan_that_ended(app, **how)
    app.browser_arrived(Tab("a browser"))

    assert app.state.scans == [], "kept before anybody said to"
    assert [(client, view_id) for client, view_id, *_ in questions] == [
        ("a browser", 0)
    ]
    assert "2 LEDs" in questions[0][2]
    # still drawn while it is being decided about
    assert [view.view_id for view in app.scene_feed.unplaced_views()] == [0]


def test_a_moved_scan_says_how_far_against_how_far_was_allowed(app, questions):
    """So someone told a still camera moved knows how far to loosen it."""
    app.state.movement_tolerance = 0.02
    a_scan_that_ended(app, moved=True, moved_by=0.0234)
    app.browser_arrived(Tab("a browser"))

    question = questions[0][2]
    assert "moved 2.3% during" in question
    assert "more than the 2% allowed" in question


def test_a_scan_only_just_over_the_tolerance_says_by_how_much(app, questions):
    """Not "moved 1%, more than the 1% allowed"."""
    a_scan_that_ended(app, moved=True, moved_by=0.0104)
    app.browser_arrived(Tab("a browser"))

    assert "moved 1.04% during" in questions[0][2]


def test_a_scan_that_lost_its_check_led_says_so_rather_than_a_distance(app, questions):
    a_scan_that_ended(app, moved=True, moved_by=None)
    app.browser_arrived(Tab("a browser"))

    question = questions[0][2]
    assert "could not be found again" in question
    assert "%" not in question


def test_a_saved_stopped_scan_keeps_only_the_leds_it_reached(app, questions):
    """What it never got to was never tried, so it is out of the range
    rather than counted as missed."""
    a_scan_that_ended(app, stopped=True)

    app.scanning.decide(0, save=True)

    (scan,) = app.state.scans
    assert scan.scan_range == "0-2"
    assert [d.led_id for d in scan.detections] == [0, 2]


def test_a_saved_moved_scan_keeps_the_whole_sweep(app, questions):
    """It ran to the end, so everything it did not find was really missed."""
    a_scan_that_ended(app, moved=True)

    app.scanning.decide(0, save=True)

    assert app.state.scans[0].scan_range == "0-100"


def test_a_discarded_scan_is_gone(app, questions):
    a_scan_that_ended(app, stopped=True)

    app.scanning.decide(0, save=False)

    assert app.state.scans == []
    assert app.scene_feed.unplaced_views() == []


def test_the_first_answer_is_the_one_that_counts(app, questions):
    a_scan_that_ended(app, stopped=True)
    app.browser_arrived("one")
    app.browser_arrived("another")

    app.scanning.decide(0, save=True)
    app.scanning.decide(0, save=False)

    assert len(app.state.scans) == 1
    assert all(modal.closed for *_, modal in questions), "a question left up"


def test_a_browser_is_asked_once(app, questions):
    """Arriving as the question goes up counts it twice over, otherwise."""
    a_scan_that_ended(app, stopped=True)
    app.browser_arrived(Tab("a browser"))
    app.browser_arrived(Tab("a browser"))

    assert len(questions) == 1


def test_scanning_waits_for_an_answer(app, questions):
    a_scan_that_ended(app, stopped=True)

    with pytest.raises(PipelineError, match="last scan"):
        app.scanning.begin()


@pytest.mark.parametrize("failure", ["stopped", "failed"])
def test_the_hardware_going_does_not_take_an_undecided_scan(app, questions, failure):
    """It finished before the fall; everything it found is already here."""
    from marimapper.events import PipelineStopped, ScanFailed

    a_scan_that_ended(app, stopped=True)

    app.handle(PipelineStopped("gone") if failure == "stopped" else ScanFailed("x"))
    app.scanning.decide(0, save=True)

    assert [d.led_id for d in app.state.scans[0].detections] == [0, 2]


def hardware_going(failure: str):
    from marimapper.events import CameraLost, PipelineStopped, ScanFailed

    return {
        "backend": PipelineStopped("gone"),
        "camera": CameraLost("unplugged"),
        "failed": ScanFailed("LED 5 was still lit."),
    }[failure]


@pytest.mark.parametrize("failure", ["backend", "camera", "failed"])
def test_the_hardware_going_mid_scan_asks_about_what_it_found(app, questions, failure):
    """One LED stuck on at the end of an hour's sweep threw the hour away."""
    capturing(app)
    app.handle(Detected(0, found=True, view_id=0, point=(0.1, 0.2)))
    app.handle(Detected(1, found=False))

    app.handle(hardware_going(failure))
    app.browser_arrived(Tab("a browser"))  # one arriving now is asked too

    assert app.state.scanning is False
    assert app.state.scan_undecided is True
    assert [(client, view_id) for client, view_id, *_ in questions] == [
        ("a browser", 0)
    ]
    assert "ended early" in questions[0][2]

    app.scanning.decide(0, save=True)

    (scan,) = app.state.scans
    assert [d.led_id for d in scan.detections] == [0]
    assert scan.scan_range == "0-1", "only what it reached was swept"


@pytest.mark.parametrize("failure", ["backend", "camera", "failed"])
def test_a_scan_the_hardware_ended_can_be_discarded(app, questions, failure):
    capturing(app)
    app.handle(Detected(0, found=True, view_id=0, point=(0.1, 0.2)))
    app.handle(hardware_going(failure))

    app.scanning.decide(0, save=False)

    assert app.capture is None
    assert app.state.scans == []
    assert app.scene_feed.unplaced_views() == []


def test_the_hardware_going_before_anything_was_found_asks_nothing(app, questions):
    capturing(app)
    app.handle(Detected(0, found=False))

    app.handle(hardware_going("backend"))

    assert app.capture is None
    assert questions == []


def test_a_late_ending_does_not_answer_the_question(app, questions):
    """Asked after a failure, a finish arriving afterwards keeps nothing by itself."""
    capturing(app)
    app.handle(Detected(0, found=True, view_id=0, point=(0.1, 0.2)))
    app.handle(hardware_going("failed"))

    app.handle(ScanFinished(view_id=0, kept=True))

    assert app.state.scans == []
    assert app.state.scan_undecided is True


@pytest.mark.parametrize("mid_scan", ["scanning", "undecided"])
@pytest.mark.parametrize("change", ["load", "new", "import_from"])
def test_the_project_cannot_change_mid_scan(app, questions, mid_scan, change):
    """Swapping it out would take the scan with it."""
    if mid_scan == "scanning":
        app.state.scan_stage = "running"
    else:
        a_scan_that_ended(app, stopped=True)

    with pytest.raises(PipelineError, match="changing project"):
        getattr(app.projects, change)("another")


@pytest.mark.parametrize("mid_scan", ["scanning", "undecided"])
def test_the_project_buttons_are_off_mid_scan(app, questions, mid_scan):
    if mid_scan == "scanning":
        app.state.scan_stage = "running"
    else:
        a_scan_that_ended(app, stopped=True)

    app.render()

    assert app.sidebar.projects_button.disabled


def test_the_project_buttons_come_back_once_it_is_decided(app, questions):
    a_scan_that_ended(app, stopped=True)
    app.scanning.decide(0, save=False)

    app.render()

    assert not app.sidebar.projects_button.disabled
    assert not app.state.scan_undecided


def test_a_browser_arriving_with_nothing_to_decide_is_not_asked(app, questions):
    app.browser_arrived(Tab("a browser"))

    assert questions == []


def test_a_scan_already_given_up_on_is_not_brought_back(app, questions):
    """The pipeline went from under it; its ending arriving late changes nothing."""
    app.handle(ScanFinished(view_id=0, kept=True, stopped=True))

    assert app.state.scans == []
    assert questions == []


def test_a_kept_scan_is_no_longer_the_one_being_captured(app):
    capturing(app)
    app.handle(Detected(0, found=True, view_id=0, point=(0.1, 0.2)))

    app.handle(ScanFinished(view_id=0, kept=True))

    assert app.capture is None


def test_a_discarded_scan_is_not_recorded(app):
    capturing(app)
    app.handle(Detected(0, found=True, view_id=0, point=(0.1, 0.2)))

    app.handle(ScanFinished(view_id=0, kept=False))

    assert app.state.scans == []
    assert app.capture is None


def test_connecting_with_a_camera_says_so(app):
    app.led_backend.connected(has_camera=True, error=None)

    assert app.state.backend_connected
    assert not app.state.connecting


def test_connecting_without_a_camera_says_so(app):
    app.led_backend.connected(has_camera=False, error=None)

    assert app.state.backend_connected


def test_a_connection_that_failed_is_not_reported_as_connected(app):
    with pytest.raises(RuntimeError):
        app.led_backend.connected(has_camera=True, error=RuntimeError("no backend"))

    assert not app.state.backend_connected
    assert not app.state.connecting


# ---------------------------------------------------------------- exporting


class Browser:
    """A client that keeps whatever it was handed."""

    def __init__(self):
        self.downloads = []

    def send_file_download(self, filename, content, save_immediately=False):
        self.downloads.append((filename, content, save_immediately))


def test_an_export_goes_back_to_the_browser_that_asked(app):
    """Nothing is written on the server: a copy belongs to whoever wanted it."""
    app.state.name = "proj"
    app.state.scans = [
        Scan(view_id=0, scan_range="3", detections=[Detection(3, 0.25, 0.5)])
    ]
    browser = Browser()

    app.apply(partial(app.export, exports.SCANS_2D, browser))

    filename, content, immediately = browser.downloads[0]
    assert filename == "proj_led_maps_2d.zip", "it did not say which project"
    assert immediately is True, "it left the file behind a link"
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        assert archive.read("led_map_2d_0_3.csv").decode().splitlines() == [
            "index,u,v",
            "3,0.250000,0.500000",
        ]


def test_an_export_leaves_nothing_beside_the_project(app, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    app.state.name = "proj"
    app.state.scans = [Scan(view_id=0, detections=[Detection(3, 0.25, 0.5)])]

    app.apply(partial(app.export, exports.SCANS_2D, Browser()))

    assert list(tmp_path.iterdir()) == []


def test_exporting_with_nothing_to_write_reaches_the_user(app):
    """PipelineError is what the loop turns into a message; anything else is logged."""
    app.state.name = "proj"

    with pytest.raises(PipelineError):
        app.apply(partial(app.export, exports.SCANS_2D, Browser()))


def test_exporting_without_a_project_says_so(app):
    with pytest.raises(PipelineError):
        app.apply(partial(app.export, exports.MAP_3D_KIND, Browser()))


def test_the_pixelblaze_map_runs_to_the_last_led_placed(app):
    """LEDs a scan saw but never placed have no position to put in it."""
    app.state.name = "proj"
    app.state.scans = [Scan(view_id=0, detections=[Detection(5, 0.1, 0.1)])]
    app.mapping.leds_3d = placed_led(0)
    browser = Browser()

    app.apply(partial(app.export, PIXELBLAZE, browser))

    filename, content, _ = browser.downloads[0]
    assert filename == "proj_pixelblaze_map.json"
    assert len(json.loads(content)) == 1


# --------------------------------- work the loop owes, and what has to wait


def test_a_queued_call_is_made_on_the_loop(app):
    """A click only ever queues; apply is where it actually happens."""
    app.state.name = "proj"
    app.state.scans = [Scan(view_id=0, detections=[Detection(1, 0.5, 0.5)])]

    app.commands.later(app.scanning.update, 0, enabled=False)
    (call,) = app.commands.drain()
    assert app.state.scans[0].enabled is True, "queueing must not do it"

    app.apply(call)

    assert app.state.scans[0].enabled is False


def test_work_that_wants_the_camera_waits_for_the_camera(app):
    """The guard the command classes used to carry, carried by the method."""
    app.state.name = "proj"
    held = threading.Event()
    app.jobs.start("Opening the camera", held.wait, lambda *_: None)

    try:
        with pytest.raises(PipelineError, match="is still going"):
            app.apply(partial(app.scanning.begin))

        # and work that doesn't want it is let through
        app.apply(partial(app.projects.save))
    finally:
        held.set()


def test_putting_the_backend_down_does_not_wait_for_the_camera(app):
    """They are separate devices on separate wires. Closing a webcam is
    seconds of cv2, and the LED driver has no business waiting for it."""
    app.state.name = "proj"
    held = threading.Event()
    app.jobs.start("Closing the camera", held.wait, lambda *_: None, lane=jobs.CAMERA)

    try:
        app.apply(
            partial(app.led_backend.disconnect)
        )  # refused before the lanes existed

        app.settle()  # as the loop does, once a tick

        assert app.state.connecting is True, "the button does not say it is busy"
    finally:
        held.set()


def test_the_camera_still_queues_behind_the_camera(app):
    """Two cv2 captures at once is the thing the lanes must not allow."""
    held = threading.Event()
    app.jobs.start("Opening the camera", held.wait, lambda *_: None, lane=jobs.CAMERA)

    try:
        with pytest.raises(Busy):
            app.jobs.start("Closing the camera", lambda: None, lambda *_: None)
    finally:
        held.set()


@pytest.mark.parametrize(
    "verb",
    [
        "scanning.begin",
        "choose_camera",
        "projects.load",
        "projects.new",
        "projects.import_from",
        "connect_camera",
        "disconnect_camera",
    ],
)
def test_the_calls_that_want_the_camera_say_so(app, verb):
    from operator import attrgetter

    assert wants_the_camera(partial(attrgetter(verb)(app)))


@pytest.mark.parametrize(
    "verb",
    [
        "projects.save",
        "pipeline.abort_scan",
        "mapping.request_reconstruction",
        "configure.set_threshold",
        "projects.delete",
        "scanning.decide",
        "browser_arrived",
        # the LED driver is its own device in its own lane
        "led_backend.connect",
        "led_backend.disconnect",
    ],
)
def test_the_calls_that_do_not_want_it_are_let_through(app, verb):
    from operator import attrgetter

    assert not wants_the_camera(partial(attrgetter(verb)(app)))


# --------------------------------------------- configuring, before a scan


class Hardware:
    """A backend and camera that record what they were asked to do."""

    def __init__(self):
        self.lit = []
        self.dark = []

    def set_test_led(self, led_id, on):
        self.lit.append((led_id, on))

    def set_dark(self, on):
        self.dark.append(on)

    def set_threshold(self, value):
        self.threshold = value

    def set_exposure(self, value):
        self.exposure = value

    def set_focus(self, value):
        self.focus = value

    def set_gain(self, value):
        self.gain = value

    # enough of a pipeline for a tick to pass through
    def poll(self):
        return []

    def reconstructing(self):
        return False

    def live_device(self):
        return None


def a_browser():
    """The dialogue is built in a client, so one has to be there."""
    from test_configure import FakeClient

    return FakeClient()


def configurable(app):
    """An app with a backend and a camera that are already connected."""
    hardware = Hardware()
    app.pipeline = hardware
    app.cameras.live = lambda: True
    app.state.name = "proj"
    app.state.backend_connected = True
    app.state.camera_connected = True
    return hardware


def test_configuring_starts_the_blink_and_goes_dark(app):
    """It shows what a scan sees from the start: that is what it is for."""
    hardware = configurable(app)
    app.state.test_led = 5

    app.configure.start(a_browser())

    assert app.configure.is_open() is True
    assert hardware.lit[-1] == (5, True)
    assert hardware.dark == [True]
    assert app.state.camera_dark is True


def test_changing_the_exposure_keeps_it_dark_at_the_new_value(app):
    hardware = configurable(app)
    app.configure.start(a_browser())

    app.configure.set_exposure(0.5)

    assert hardware.dark[-1] is True
    assert app.state.camera_dark is True
    assert app.state.camera.exposure_ms == 0.5
    assert hardware.exposure == 0.5, "the camera is told milliseconds too"


def test_the_exposure_outside_configure_changes_nothing_to_look_at(app):
    hardware = configurable(app)

    app.configure.set_exposure(16.0)

    assert hardware.dark == []


@pytest.mark.parametrize("saved, applied", [(66.7, 30.0), (0.01, 0.1), (None, 1.0)])
def test_configure_applies_the_exposure_its_slider_shows(
    app, monkeypatch, saved, applied
):
    """The slider only reaches 0.1 to 30 ms: it showed 30 while the camera
    ran at its own 66.7, brighter than it said."""
    # an OS with a slider, even on the macOS runner
    monkeypatch.setattr("marimapper.ui.configure.exposure_settable", lambda: True)
    hardware = configurable(app)
    app.state.camera.exposure_ms = saved

    app.configure.start(a_browser())

    assert app.state.camera.exposure_ms == applied
    assert hardware.exposure == applied


def test_configure_leaves_an_exposure_in_range_alone(app):
    hardware = configurable(app)
    app.state.camera.exposure_ms = 2.5

    app.configure.start(a_browser())

    assert app.state.camera.exposure_ms == 2.5
    assert not hasattr(hardware, "exposure"), "nothing sent"


def test_configure_leaves_exposure_alone_where_it_can_t_be_set(app):
    configurable(app)
    app.state.camera_controls_exposure = False
    app.state.camera.exposure_ms = 66.7

    app.configure.start(a_browser())

    assert app.state.camera.exposure_ms == 66.7


def test_configure_leaves_exposure_alone_on_macos(app, monkeypatch):
    monkeypatch.setattr("marimapper.ui.configure.exposure_settable", lambda: False)
    hardware = configurable(app)
    app.state.camera.exposure_ms = 66.7

    app.configure.start(a_browser())

    assert app.state.camera.exposure_ms == 66.7
    assert not hasattr(hardware, "exposure"), "nothing sent"


def test_cancel_puts_back_an_exposure_the_slider_could_not_show(app):
    hardware = configurable(app)
    app.state.camera.exposure_ms = 66.7
    app.configure.start(a_browser())

    app.configure.cancel()

    assert app.state.camera.exposure_ms == 66.7
    assert hardware.exposure == 66.7


def test_cancel_puts_back_what_it_was_opened_with(app):
    hardware = configurable(app)
    app.state.camera.exposure_ms, app.state.camera.threshold = 1.0, 128
    app.state.test_led = 3
    app.configure.start(a_browser())
    app.configure.set_exposure(4.0)
    app.configure.set_threshold(200)
    app.configure.set_led(9)

    app.configure.cancel()

    assert app.configure.is_open() is False
    assert (app.state.camera.exposure_ms, app.state.camera.threshold) == (1.0, 128)
    assert app.state.test_led == 3
    # and the camera itself, not just the record of it
    assert (hardware.exposure, hardware.threshold) == (1.0, 128)
    assert hardware.dark[-1] is False, "putting the exposure back took it dark"
    assert hardware.lit[-1] == (9, False), "the LED was left blinking"


def test_focus_and_gain_are_kept_and_reach_the_camera(app):
    hardware = configurable(app)
    app.configure.start(a_browser())

    app.configure.set_focus(40)
    app.configure.set_gain(12)
    assert (app.state.camera.focus, app.state.camera.gain) == (40, 12)
    assert (hardware.focus, hardware.gain) == (40, 12)
    assert hardware.dark[-1] is True, "still showing what a scan sees"

    app.configure.set_autofocus(True)
    assert app.state.camera.autofocus is True
    assert hardware.focus is None, "None hands focus to the camera"


def test_cancel_puts_focus_and_gain_back_too(app):
    hardware = configurable(app)
    app.configure.start(a_browser())
    app.configure.set_autofocus(True)
    app.configure.set_focus(40)
    app.configure.set_gain(12)

    app.configure.cancel()

    camera = app.state.camera
    assert (camera.autofocus, camera.focus, camera.gain) == (False, 0, 0)
    assert (hardware.focus, hardware.gain) == (0, 0)


def test_a_camera_opens_with_the_project_s_focus_and_gain(app):
    app.cameras.change(autofocus=False, focus=40, gain=12)
    spec = app.cameras.spec(app.state.camera)
    assert (spec.focus, spec.gain) == (40, 12)

    app.cameras.change(autofocus=True)
    assert app.cameras.spec(app.state.camera).focus is None


def test_cancel_does_not_say_anyone_looked(app):
    configurable(app)
    app.configure.start(a_browser())

    app.configure.cancel()

    assert app.state.camera.prepared is False


def test_cancel_with_nothing_open_does_nothing(app):
    hardware = configurable(app)

    app.configure.cancel()

    assert hardware.dark == []


def test_done_puts_the_camera_back_and_stops_the_blink(app):
    hardware = configurable(app)
    app.state.test_led = 3
    app.configure.start(a_browser())
    app.configure.set_exposure(16.0)

    app.configure.done()

    assert app.configure.is_open() is False
    assert hardware.dark[-1] is False
    assert hardware.lit[-1] == (3, False)


def test_done_is_what_a_scan_waits_for(app):
    configurable(app)
    assert app.state.camera.prepared is False

    app.configure.start(a_browser())
    app.configure.done()

    assert app.state.camera.prepared is True


def test_configure_waits_for_a_camera_that_can_actually_see(app):
    """camera_connected goes true the moment Connect is pressed."""
    configurable(app)
    app.state.camera_opening = True

    app.sidebar.render(app.state, False)

    assert app.sidebar.configure_button.disabled is True


def test_done_twice_over_is_harmless(app):
    configurable(app)
    app.configure.start(a_browser())
    app.configure.done()

    app.configure.done()

    assert app.configure.is_open() is False


def test_choosing_another_led_moves_the_blink(app):
    hardware = configurable(app)
    app.configure.start(a_browser())

    app.configure.set_led(9)

    assert app.state.test_led == 9
    assert hardware.lit[-2][1] is False, "the old one was left blinking"
    assert hardware.lit[-1] == (9, True)


def test_disconnecting_the_camera_closes_the_dialogue(app):
    """Nothing to look through, so nothing to look at."""
    hardware = configurable(app)
    app.configure.start(a_browser())
    app.configure.set_exposure(16.0)

    app.choose_camera(NO_CAMERA)

    assert app.configure.is_open() is False
    assert hardware.dark[-1] is False


def test_losing_the_backend_closes_the_dialogue(app):
    hardware = configurable(app)
    app.configure.start(a_browser())

    app.led_backend.disconnected(None)

    assert app.configure.is_open() is False
    assert hardware.lit[-1][1] is False


def test_a_pipeline_that_falls_over_closes_the_dialogue(app):
    """Otherwise it sits open over a camera that has gone, and so does the
    flag that disables the button for the rest of the session."""
    from marimapper.events import PipelineStopped

    configurable(app)
    app.configure.start(a_browser())

    app.handle(PipelineStopped("the capture pipeline stopped"))

    assert app.configure.is_open() is False
    app.sidebar.render(app.state, app.configure.is_open())
    app.state.backend_connected = True
    app.sidebar.render(app.state, app.configure.is_open())
    assert app.sidebar.configure_button.disabled is False


# --------------------------------- closing is not the same as confirming


def test_losing_the_camera_does_not_count_as_having_looked(app):
    """prepared means somebody set the thresholds, not that a dialogue shut."""
    configurable(app)
    app.configure.start(a_browser())

    app.choose_camera(NO_CAMERA)

    assert app.state.camera.prepared is False


def test_losing_the_backend_does_not_count_either(app):
    configurable(app)
    app.configure.start(a_browser())

    app.led_backend.disconnected(None)

    assert app.state.camera.prepared is False


def test_a_pipeline_falling_over_does_not_count_either(app):
    from marimapper.events import PipelineStopped

    configurable(app)
    app.configure.start(a_browser())

    app.handle(PipelineStopped("gone"))

    assert app.state.camera.prepared is False


def test_only_done_counts(app):
    configurable(app)
    app.configure.start(a_browser())

    app.configure.done()

    assert app.state.camera.prepared is True


def test_done_with_nothing_open_confirms_nothing(app):
    """A stray press cannot mark a project prepared by itself."""
    configurable(app)

    app.configure.done()

    assert app.state.camera.prepared is False


# ----------------------------------- a dialogue that never went up


def test_without_a_browser_nothing_believes_it_is_open(app):
    """The flag used to go up before the dialogue did, and stay up."""
    hardware = configurable(app)

    app.configure.start(client=None)

    assert app.configure.is_open() is False
    assert hardware.lit == [], "it started blinking at a dialogue that isn't there"
    app.sidebar.render(app.state, app.configure.is_open())
    assert app.sidebar.configure_button.disabled is False


# ----------------------------------------------------------------- the gates


def gates(app):
    app.sidebar.render(app.state, app.configure.is_open())
    return (
        not app.sidebar.configure_button.disabled,
        app.sidebar.scan_control.scan_button.label == SCAN_LABELS[0]
        and not app.sidebar.scan_control.scan_button.disabled,
    )


def test_nothing_is_offered_without_both_halves(app):
    configurable(app)

    for backend, camera in ((False, False), (True, False), (False, True)):
        app.state.backend_connected = backend
        app.state.camera_connected = camera
        assert gates(app) == (False, False)


def test_both_connected_offers_configure_but_not_a_scan(app):
    configurable(app)

    assert gates(app) == (True, False)


def test_once_configured_a_scan_is_offered(app):
    configurable(app)
    app.configure.start(a_browser())
    app.configure.done()

    assert gates(app) == (True, True)


def test_the_button_says_reconfigure_once_it_has_been_done(app):
    configurable(app)
    app.sidebar.render(app.state, False)
    button = app.sidebar.configure_button
    before = button.label

    app.configure.start(a_browser())
    app.configure.done()
    app.sidebar.render(app.state, False)

    assert button.label != before, "it says it has been done"


def test_configuring_survives_losing_the_hardware(app):
    """Set once per project: it is a thing someone did, not a live reading."""
    configurable(app)
    app.configure.start(a_browser())
    app.configure.done()

    app.state.camera_connected = False
    assert gates(app) == (False, False)

    app.state.camera_connected = True
    assert gates(app) == (True, True), "it asked to be configured again"


def test_a_scan_in_flight_closes_everything_down(app):
    configurable(app)
    app.configure.start(a_browser())
    app.configure.done()

    app.state.scan_stage = "running"

    assert gates(app) == (False, False)
    assert app.sidebar.scan_control.scan_button.label == SCAN_LABELS[2]
    assert app.sidebar.scan_control.scan_button.disabled is False


def test_one_button_starts_and_stops_a_scan(app):
    """The same shape as Connect: Start Scan, Starting..., Stop Scan, Stopping..."""
    configurable(app)
    app.configure.start(a_browser())
    app.configure.done()
    button = app.sidebar.scan_control.scan_button

    def drawn():
        app.sidebar.render(app.state, False, app.capture)
        return button.label, button.disabled

    assert drawn() == ("Start Scan", False)
    app.state.scan_stage = "running"
    capturing(app, leds="0-2")
    assert drawn() == ("Starting...", True), "before the first LED is looked at"
    app.capture.detected(0, None)
    assert drawn() == ("Stop Scan", False)
    app.state.scan_stage = "stopping"
    assert drawn() == ("Stopping...", True)


# ------------------------------------- every panel the app owns gets drawn


def panels(app) -> dict:
    """Whatever the app is holding that draws itself into a container, found
    by asking.

    Not a list: a list goes stale the moment a panel is added, and this test
    exists because something that was never drawn shipped that way.
    """
    return {
        name: thing
        for name, thing in vars(app).items()
        if hasattr(thing, "render") and hasattr(thing, "_container")
    }


def test_there_are_panels_to_find(app):
    """Guard the guard: a broken search would pass every test below."""
    assert len(panels(app)) >= 1


def test_the_loop_draws_every_panel(app):
    """A panel shipped invisible once, because nothing called its render.

    Each panel's own tests drive render() directly, so none of them can
    notice that the app never does.
    """
    app.state.backend_connected = True
    app.render()

    empty = [name for name, panel in panels(app).items() if not panel._handles]
    assert empty == [], f"{empty} were never drawn"


def a_webcam(state):
    state.camera = CameraConfig(source=WEBCAM, device=0)


# What each panel is the one responsible for noticing, and how it shows it.
# Checked against what the app actually holds, so a new panel fails here
# until it says what it watches rather than quietly never changing. Both are
# built once and changed in place: rebuilding took the camera's preview with
# it, and could leave the scans showing none.
NOTICES = {
    "scan_list": (
        lambda state: setattr(state, "scans", [Scan(view_id=0)]),
        lambda panel: 0 in panel._rows,
    ),
    "camera_panel": (a_webcam, lambda panel: panel._advanced.visible),
}


def test_the_loop_draws_the_camera_panel(app):
    app.render()

    assert app.camera_panel._device is not None, "the loop never drew it"


def test_every_panel_says_what_it_watches(app):
    assert set(panels(app)) == set(NOTICES), "a new panel needs a line in NOTICES"


def test_every_panel_notices_its_own_change(app):
    """A panel the loop renders but never changes is the same bug, later."""
    app.render()

    for change, _shows in NOTICES.values():
        change(app.state)
    app.render()

    missed = [
        name for name, panel in panels(app).items() if not NOTICES[name][1](panel)
    ]
    assert missed == [], f"{missed} did not notice"


# ------------------------------------------- a browser that goes away


def test_something_is_listening_for_a_browser_leaving(app):
    """browser_left working is no use if nothing ever calls it.

    Removing the subscription left every test below passing, which is the
    whole reason this one is here.
    """
    subscribed = app.server._client_disconnect_cb

    assert subscribed, "nothing is listening for a client disconnect"
    assert any(getattr(cb, "__self__", None) is app.controls for cb in subscribed), (
        "the disconnect callback is not one of ours"
    )


def test_a_browser_leaving_reaches_the_app(app):
    """Through the queue: viser awaits the callback on its own loop."""
    import asyncio
    import inspect

    browser = a_browser()
    for callback in app.server._client_disconnect_cb:
        if inspect.iscoroutinefunction(callback):
            asyncio.run(callback(browser))
        else:
            callback(browser)

    queued = [describe(call) for call in app.commands.drain()]

    assert "browser_left" in queued


def test_a_refreshed_browser_does_not_strand_the_dialogue(app):
    """The dialogue lives in one browser. Pages get refreshed."""
    hardware = configurable(app)
    browser = a_browser()
    app.configure.start(browser)
    app.configure.set_exposure(16.0)

    app.browser_left(browser)

    assert app.configure.is_open() is False
    assert hardware.dark[-1] is False, "it left the camera dark"
    assert hardware.lit[-1][1] is False, "it left an LED blinking"
    app.sidebar.render(app.state, app.configure.is_open())
    assert app.sidebar.configure_button.disabled is False


def test_another_browser_leaving_is_not_our_business(app):
    configurable(app)
    mine = a_browser()
    app.configure.start(mine)

    app.browser_left(a_browser())

    assert app.configure.is_open() is True


def test_a_browser_leaving_with_nothing_open_is_harmless(app):
    configurable(app)

    app.browser_left(a_browser())

    assert app.configure.is_open() is False


# ------------------------------------------- starting from somebody's CSVs


def test_the_splash_only_offers_an_import_when_one_was_named(app):
    assert app.import_from is None


def some_maps(tmp_path, name="rig"):
    maps = tmp_path / name
    maps.mkdir()
    (maps / "led_map_2d_0.csv").write_text("index,u,v\n0,0.1,0.1")
    (maps / "led_map_2d_1.csv").write_text("index,u,v\n1,0.2,0.2")
    return maps


def test_an_imported_project_is_named_by_whoever_made_it(app, tmp_path):
    """The same question New Project asks, with a different answer at the end."""
    app.projects.import_from("the ceiling", some_maps(tmp_path))

    assert app.state.name == "the ceiling"
    assert [scan.view_id for scan in app.state.scans] == [0, 1]


def test_importing_from_nowhere_reaches_the_user(app, tmp_path):
    with pytest.raises(PipelineError, match="not a directory"):
        app.projects.import_from("somewhere", tmp_path / "nowhere")


def test_importing_falls_back_to_what_was_named_on_the_way_in(app, tmp_path):
    app.import_from = str(some_maps(tmp_path))

    app.projects.import_from("mine")  # the splash passes no directory

    assert len(app.state.scans) == 2


def test_a_custom_driver_is_offered_but_not_chosen(app, tmp_path, monkeypatch):
    """Just another entry: a new project still starts on Choose your backend."""
    from marimapper.backends import backend_utils
    from marimapper.ui import backends

    monkeypatch.setattr(backend_utils, "BACKENDS", backend_utils.BACKENDS)
    monkeypatch.setattr(backend_utils, "BY_NAME", backend_utils.BY_NAME)
    backend_utils.use_custom_backend(tmp_path / "my_rig.py")

    app.projects.started("fresh")
    app.render()

    assert app.state.backend == ""
    assert "my_rig" in backends.choices()
    assert app.led_backend.ui.spec is None, "the custom driver's settings are showing"


# --------------------------------------------------------- renaming a project


def test_renaming_the_open_project_renames_what_is_on_screen(app):
    app.projects.started("ceiling")
    app.state.led_fill = 7  # not saved under the old name yet

    app.projects.rename("ceiling", "the-ceiling")

    assert app.state.name == "the-ceiling"
    assert project.list_projects() == ["the-ceiling"]
    assert project.load("the-ceiling")["led_fill"] == 7


def test_renaming_another_project_leaves_the_open_one_alone(app):
    app.projects.started("ceiling")
    project.save("shed", {"name": "shed"})

    app.projects.rename("shed", "the-shed")

    assert app.state.name == "ceiling"
    assert sorted(project.list_projects()) == ["ceiling", "the-shed"]


def test_a_renamed_project_can_be_opened_again(app):
    app.projects.started("ceiling")
    app.projects.rename("ceiling", "roof")

    app.projects.opened("roof")

    assert app.state.name == "roof"


# --------------------------------------------------------------- the sweep


def test_the_ui_is_served_to_this_machine_and_no_further(app):
    """Every button writes to disk and nothing asks who is pressing it."""
    assert app.server.get_host() == "127.0.0.1"


def test_the_filename_says_which_project_this_is(app, tmp_path):
    """Not the name inside the file, which a hand-edited one disagrees with."""
    project.save("honest", {"name": "../../../../escaped"})

    app.projects.opened("honest")

    assert app.state.name == "honest"


def test_a_project_naming_somewhere_else_cannot_write_there(app, tmp_path):
    outside = project.projects_directory().parent / "escaped.marimapper"
    project.save("gift", {"name": "../escaped", "led_fill": 4})

    app.projects.opened("gift")
    app.projects.save()

    assert not outside.exists()
    assert project.list_projects() == ["gift"]


def test_a_project_that_cannot_be_read_reaches_the_user(app):
    project.save("broken", {"name": "broken", "scans": 7})

    with pytest.raises(PipelineError, match="Could not open"):
        app.projects.opened("broken")


def test_a_broken_project_leaves_the_open_one_alone(app):
    app.projects.started("working")
    app.state.led_fill = 6
    project.save("broken", {"name": "broken", "scans": 7})

    with pytest.raises(PipelineError):
        app.projects.opened("broken")

    assert app.state.name == "working"
    assert app.state.led_fill == 6


# ------------------------------------------------ where somebody put the map


def a_moved_map(app, led_id=0, position=(1.0, 2.0, 3.0)):
    """One reconstructed LED, and a handle pushed ten along x."""
    led_map = LedMap.of({led_id: position})
    app.mapping.leds_3d = led_map
    app.state.map_transform = Transform(position=(10.0, 0.0, 0.0))
    return led_map


def test_moving_the_map_is_saved_with_the_project(app):
    app.projects.started("turned")

    app.mapping.map_moved(
        Transform(position=(1.0, 2.0, 3.0), wxyz=(0.0, 1.0, 0.0, 0.0))
    )
    app.projects.save()

    saved = project.load("turned")["map_transform"]
    assert tuple(saved["position"]) == (1.0, 2.0, 3.0)
    assert tuple(saved["wxyz"]) == (0.0, 1.0, 0.0, 0.0)


def test_a_project_opens_the_way_it_was_left(app):
    app.projects.started("turned")
    app.mapping.map_moved(Transform(position=(1.0, 2.0, 3.0)))
    app.projects.save()

    app.projects.started("elsewhere")
    assert app.state.map_transform.is_identity()

    app.projects.opened("turned")

    assert app.state.map_transform == Transform(position=(1.0, 2.0, 3.0))


def test_a_project_saved_before_the_handle_existed_still_opens(app):
    project.save("ancient", {"name": "ancient", "scan_range": "0-10"})

    app.projects.opened("ancient")

    assert app.state.map_transform.is_identity()


def test_the_handle_coming_back_round_is_not_a_change(app):
    """render() writes the handle, which viser reports as an update."""
    app.projects.started("turned")
    app.mapping.map_moved(Transform(position=(1.0, 0.0, 0.0)))
    app.state.redrawn()

    app.mapping.map_moved(Transform(position=(1.0, 0.0, 0.0)))

    assert not app.state.dirty()


def test_resetting_puts_the_map_back(app):
    app.projects.started("turned")
    app.mapping.map_moved(Transform(position=(1.0, 2.0, 3.0)))

    said = []
    app.say = lambda message, error=False: said.append(message)

    app.mapping.reset_transform()

    assert app.state.map_transform.is_identity()
    assert said == [], "the map moving back says it already"


def test_a_3d_export_comes_out_where_the_map_is_shown(app):
    app.projects.started("turned")
    a_moved_map(app)

    browser = Browser()
    app.export(exports.MAP_3D_KIND, browser)

    rows = browser.downloads[0][1].decode().splitlines()
    assert rows[1].startswith("0,11.000000,2.000000,3.000000")


def test_a_pixelblaze_map_is_moved_too(app):
    app.projects.started("turned")
    a_moved_map(app)

    browser = Browser()
    app.export(PIXELBLAZE, browser)

    sent = json.loads(browser.downloads[0][1].decode())
    assert sent[0] == pytest.approx([11.0, 2.0, 3.0])


def test_exporting_does_not_move_the_map_it_came_from(app):
    app.projects.started("turned")
    led = a_moved_map(app)

    app.export(exports.MAP_3D_KIND, Browser())

    assert np.allclose(led.positions[0], [1.0, 2.0, 3.0])


def test_the_2d_export_is_not_a_map_and_is_not_moved(app):
    """Detections are where a camera saw them, not where the map sits."""
    app.projects.started("turned")
    app.state.scans = [Scan(view_id=0, detections=[Detection(0, 0.25, 0.75)])]
    app.state.map_transform = Transform(position=(10.0, 0.0, 0.0))

    browser = Browser()
    app.export(exports.SCANS_2D, browser)

    archive = zipfile.ZipFile(io.BytesIO(browser.downloads[0][1]))
    body = archive.read(archive.namelist()[0]).decode()
    assert "0,0.250000,0.750000" in body


def drag_the_handle(app, position):
    """Move the map the way viser reports a drag, event and all.

    Built from viser's own event type rather than a stand-in: passing the
    handle instead of the event is exactly the mistake this is here to
    catch, and a stand-in would have agreed with it.
    """
    gizmo = app.scene.gizmo()
    gizmo.position = np.array(position, dtype=float)

    event = viser.TransformControlsEvent(
        client=None, client_id=None, target=gizmo, phase="end"
    )
    for callback in gizmo._impl_aux.update_cb:
        callback(event)

    for command in app.commands.drain():
        command()


def test_something_is_listening_for_the_map_being_moved(app):
    """Removing the subscription leaves every test above passing: they all
    call map_moved directly, and nothing would ever call it for real."""
    assert app.scene.gizmo()._impl_aux.update_cb, "nothing hears the handle"


def test_dragging_the_handle_reaches_the_state(app):
    """End to end through viser's own callback, which hands over an event."""
    app.projects.started("turned")

    drag_the_handle(app, (1.0, 2.0, 3.0))

    assert app.state.map_transform == Transform(position=(1.0, 2.0, 3.0))


def test_a_save_says_where_it_went(app, caplog):
    import logging

    from marimapper.ui import project

    app.projects.started("where-to")
    with caplog.at_level(logging.INFO):
        app.projects.save()

    assert str(project.path_for("where-to")) in caplog.text


def test_a_drag_is_saved_without_anyone_asking(app):
    app.projects.started("turned")

    drag_the_handle(app, (4.0, 0.0, 0.0))
    app.projects.save()

    assert tuple(project.load("turned")["map_transform"]["position"]) == (4.0, 0.0, 0.0)


def test_the_handle_is_put_back_where_the_project_left_it(app):
    app.projects.started("turned")
    app.mapping.map_moved(Transform(position=(1.0, 2.0, 3.0)))

    app.render()

    assert tuple(app.scene.gizmo().position) == (1.0, 2.0, 3.0)


def test_the_reconstruction_is_solved_with_the_project_s_camera_model(app):
    """The dropdown writes it to the state; this is the rest of the wire."""
    app.projects.started("lens")
    app.state.camera_model = "OPENCV"
    app.state.scans = [
        Scan(view_id=0, detections=[Detection(0, 0.1, 0.2)]),
        Scan(view_id=1, detections=[Detection(0, 0.3, 0.4)]),
    ]

    asked = {}
    app.pipeline.reconstruct = lambda request, camera_model=None: asked.update(
        model=camera_model
    )

    app.mapping.request_reconstruction()

    assert asked["model"] == "OPENCV"


def test_the_next_scan_uses_the_movement_check_as_it_is_now(app):
    """Not as it was when the backend was connected."""
    app.projects.started("sweep")
    app.state.check_movement = False
    app.state.scan_range = "0-2"

    app.state.movement_tolerance = 0.04

    asked = {}

    def start_scan(leds, view_id, check_movement=None, movement_tolerance=None):
        asked.update(checked=check_movement, tolerance=movement_tolerance)

    app.pipeline.start_scan = start_scan
    app.pipeline.connected = lambda: True
    app.cameras.live = lambda: True
    app.state.backend_connected = True
    app.state.camera_connected = True
    app.cameras.change(prepared=True)

    app.scanning.begin()

    assert asked["checked"] is False
    assert asked["tolerance"] == 0.04


def test_a_scan_keeps_the_size_and_format_it_was_taken_at(app):
    """So a later scan at another size can be warned about."""
    app.projects.started("sized")
    app.state.scan_range = "0-2"
    app.state.camera = CameraConfig(
        source=WEBCAM, device=0, width=1920, height=1080, fourcc="MJPG"
    )
    app.pipeline.start_scan = lambda *args, **kwargs: None
    app.pipeline.connected = lambda: True
    app.cameras.live = lambda: True
    app.state.backend_connected = True
    app.state.camera_connected = True
    app.cameras.change(prepared=True)

    app.scanning.begin()

    assert app.capture.as_scan().taken_at == "1920x1080 MJPG"


# ------------------------------------------------------ auto-reconstruct


def solving_by_hand(app, record) -> list:
    """The pipeline's reconstructions, stood in for: one is on its way from
    being asked for until a result is handled. record(request, camera_model)
    is what is written down for each."""
    from marimapper.events import ReconstructFailed

    sent, in_flight = [], [False]

    def reconstruct(request, camera_model=None):
        sent.append(record(request, camera_model))
        in_flight[0] = True

    handle = app.handle

    def handled(event):
        if isinstance(event, (Reconstructed, ReconstructFailed)):
            in_flight[0] = False
        handle(event)

    app.pipeline.reconstruct = reconstruct
    app.pipeline.reconstructing = lambda: in_flight[0]
    app.handle = handled
    return sent


def a_project_with_two_scans(app) -> list:
    """Every reconstruction asked of the pipeline, by its camera model."""
    app.state.name = "proj"
    app.state.scans = [
        Scan(view_id=0, detections=[Detection(0, 0.1, 0.2)]),
        Scan(view_id=1, detections=[Detection(0, 0.3, 0.4)]),
    ]
    return solving_by_hand(app, lambda _request, camera_model: camera_model)


def test_auto_reconstruct_is_on_by_default():
    assert MMState().auto_reconstruct is True


def test_with_auto_on_a_change_rebuilds_the_map(app):
    sent = a_project_with_two_scans(app)

    app.scanning.update(0, enabled=True)

    assert len(sent) == 1
    app.settle()
    assert app.state.reconstructing is True


def test_with_auto_off_a_change_leaves_the_map_alone(app):
    sent = a_project_with_two_scans(app)
    app.state.auto_reconstruct = False

    app.scanning.update(0, enabled=True)
    app.mapping.request_reconstruction()

    assert sent == []
    app.settle()
    assert app.state.reconstructing is False


def test_reconstruct_now_rebuilds_whatever_the_setting(app):
    sent = a_project_with_two_scans(app)
    app.state.auto_reconstruct = False

    app.mapping.reconstruct_now()

    assert len(sent) == 1


def test_turning_auto_back_on_catches_up(app):
    sent = a_project_with_two_scans(app)
    app.mapping.set_auto_reconstruct(False)
    app.scanning.update(0, enabled=True)

    app.mapping.set_auto_reconstruct(True)

    assert len(sent) == 1


def test_deleting_a_scan_takes_it_out_says_so_and_rebuilds_without_it(app):
    sent = solving_by_hand(
        app, lambda request, _model: sorted({led.view_id for led in request.leds_2d})
    )
    app.state.name = "proj"
    app.state.scans = [
        Scan(view_id=0, detections=[Detection(0, 0.1, 0.2)]),
        Scan(view_id=1, detections=[Detection(0, 0.3, 0.4)], label="Front"),
        Scan(view_id=2, detections=[Detection(0, 0.5, 0.6)]),
    ]
    said = said_by(app)

    app.scanning.delete(1)

    assert [scan.view_id for scan in app.state.scans] == [0, 2]
    assert said == [("Removed Front", False)]
    assert sent == [[0, 2]], "the map was rebuilt from what is left"


def test_deleting_a_scan_that_is_already_gone_changes_nothing_else(app):
    app.state.scans = [Scan(view_id=0, detections=[Detection(0, 0.1, 0.2)])]
    said = said_by(app)

    app.scanning.delete(7)

    assert [scan.view_id for scan in app.state.scans] == [0]
    assert said == []


def test_opening_a_project_shows_its_map_with_auto_off(app, tmp_path, monkeypatch):
    """The map is never saved; opening without one would show nothing."""
    from marimapper.ui import project as projects

    monkeypatch.setattr(
        projects,
        "load",
        lambda name: {
            "auto_reconstruct": False,
            "scans": [
                {"view_id": 0, "detections": "0,0.1,0.2"},
                {"view_id": 1, "detections": "0,0.3,0.4"},
            ],
        },
    )
    sent = a_project_with_two_scans(app)

    app.projects.opened("elsewhere")

    assert app.state.auto_reconstruct is False
    assert len(sent) == 1


def test_the_tab_says_what_it_is_doing(app):
    app.state.name = "proj"

    app.state.reconstructing = True
    app.render()
    assert app.sidebar.reconstruction.reconstruction_status.content == "Reconstructing"

    app.state.reconstructing = False
    app.render()
    assert app.sidebar.reconstruction.reconstruction_status.content == "Done"


def test_reconstruct_now_only_appears_with_auto_off(app):
    app.render()
    assert app.sidebar.reconstruction.reconstruct_now_button.visible is False

    app.state.auto_reconstruct = False
    app.render()
    assert app.sidebar.reconstruction.reconstruct_now_button.visible is True


# ------------------------------------------- reconstructing while scanning


def scanning_live(app, view_id=2) -> list:
    """A project with two kept scans and a third being scanned."""
    a_project_with_two_scans(app)
    sent = solving_by_hand(
        app, lambda request, _model: sorted({led.view_id for led in request.leds_2d})
    )
    app.state.scan_stage = "running"
    app.state.reconstruct_delay = 0  # each test that wants one sets it
    capturing(app, view_id=view_id)
    return sent


def found(app, led_id, view_id=2):
    app.handle(Detected(led_id, found=True, view_id=view_id, point=(0.5, 0.5)))


def test_a_scan_is_reconstructed_as_it_goes(app):
    sent = scanning_live(app)
    found(app, 0)

    app.mapping.reconstruct_live()

    assert sent == [[0, 1, 2]], "the scan in flight was left out"


def test_one_live_reconstruction_at_a_time(app):
    sent = scanning_live(app)
    found(app, 0)
    app.mapping.reconstruct_live()
    found(app, 1)

    app.mapping.reconstruct_live()  # the first has not come back yet

    assert len(sent) == 1


def test_the_next_goes_once_the_last_has_landed(app):
    sent = scanning_live(app)
    found(app, 0)
    app.mapping.reconstruct_live()
    found(app, 1)

    app.handle(Reconstructed(LedMap.empty()))  # the result lands
    app.mapping.reconstruct_live()

    assert len(sent) == 2


def test_nothing_new_found_means_nothing_new_to_solve(app):
    sent = scanning_live(app)
    found(app, 0)
    app.mapping.reconstruct_live()
    app.handle(Reconstructed(LedMap.empty()))

    app.mapping.reconstruct_live()

    assert len(sent) == 1


def test_the_delay_holds_the_next_one_back(app):
    sent = scanning_live(app)
    app.state.reconstruct_delay = 60
    found(app, 0)
    app.handle(Reconstructed(LedMap.empty()))  # just landed

    app.mapping.reconstruct_live()

    assert sent == []


def test_nothing_live_with_auto_reconstruct_off(app):
    sent = scanning_live(app)
    app.state.auto_reconstruct = False
    found(app, 0)

    app.mapping.reconstruct_live()

    assert sent == []


def test_one_view_is_not_handed_to_colmap(app):
    """colmap places nothing from a single view, so it is not asked."""
    sent = []
    app.state.name = "proj"
    app.pipeline.reconstruct = lambda request, camera_model=None: sent.append(1)
    app.state.scan_stage = "running"
    capturing(app)
    found(app, 0, view_id=0)

    app.mapping.reconstruct_live()

    assert sent == []
    app.settle()
    assert app.state.reconstructing is False


def test_a_setting_changed_mid_scan_keeps_the_scan_in_the_map(app):
    """A camera model change rebuilds -- and must not drop what is in flight."""
    sent = scanning_live(app)
    found(app, 0)

    app.mapping.request_reconstruction()

    assert sent == [[0, 1, 2]]


def test_a_kept_scan_gets_one_last_reconstruction(app):
    sent = scanning_live(app)
    found(app, 0)
    app.mapping.reconstruct_live()
    app.handle(Reconstructed(LedMap.empty()))

    app.handle(ScanFinished(view_id=2, kept=True))

    assert sent[-1] == [0, 1, 2]
    assert len(sent) == 2


def test_a_discarded_scan_is_taken_back_out_of_the_map(app, questions):
    sent = scanning_live(app)
    found(app, 0)
    app.mapping.reconstruct_live()
    app.handle(Reconstructed(LedMap.empty()))
    app.handle(ScanFinished(view_id=2, kept=True, stopped=True))

    app.scanning.decide(2, save=False)

    assert sent[-1] == [0, 1], "the discarded scan is still in the map"


def test_a_scan_lost_to_the_hardware_is_taken_back_out(app, questions):
    from marimapper.events import PipelineStopped

    sent = scanning_live(app)
    found(app, 0)
    app.mapping.reconstruct_live()
    app.handle(Reconstructed(LedMap.empty()))

    app.handle(PipelineStopped("gone"))
    app.scanning.decide(2, save=False)

    assert sent[-1] == [0, 1]


# ------------------------------------------------- a camera the map left out


def a_map_placing(*view_ids) -> LedMap:
    """One LED, seen by these scans' cameras: the map places them."""
    return LedMap.of(
        {0: (0.0, 0.0, 0.0)},
        [View(view_id) for view_id in view_ids],
        seen_from={0: view_ids},
    )


def kept_and_rebuilding(app) -> list:
    """View 2 kept on top of 0 and 1; what waited for OK."""
    told = []
    app.tell = told.append
    scanning_live(app)
    found(app, 0)
    app.handle(ScanFinished(view_id=2, kept=True))
    return told


def test_a_kept_scan_whose_camera_the_map_left_out_waits_for_ok(app):
    told = kept_and_rebuilding(app)

    app.handle(Reconstructed(a_map_placing(0, 1)))

    assert len(told) == 1
    assert told[0].startswith("The camera for 06 Nov 14:03:22 couldn't be placed")


def test_a_kept_scan_the_map_placed_says_nothing(app):
    told = kept_and_rebuilding(app)

    app.handle(Reconstructed(a_map_placing(0, 1, 2)))

    assert told == []


def test_a_camera_left_out_is_said_once_not_every_map(app):
    told = kept_and_rebuilding(app)

    app.handle(Reconstructed(a_map_placing(0, 1)))
    app.handle(Reconstructed(a_map_placing(0, 1)))

    assert len(told) == 1


def test_a_map_landing_mid_scan_is_not_judged(app):
    """Early in a scan, a camera is often not placed yet."""
    told = []
    app.tell = told.append
    scanning_live(app)
    app.mapping.check_placed(1)  # kept before this scan started
    found(app, 0)

    app.handle(Reconstructed(a_map_placing(0)))

    assert told == []


def test_only_the_last_map_asked_for_is_judged(app):
    """One sent before the scan was kept doesn't have it in."""
    told = kept_and_rebuilding(app)
    app.pipeline.reconstructing = lambda: True  # the one with it in is next

    app.handle(Reconstructed(a_map_placing(0, 1)))

    assert told == []


def test_another_project_forgets_the_scans_left_to_check(app):
    """Its scans share view ids with the last one's."""
    told = kept_and_rebuilding(app)

    app.projects.started("fresh")
    app.state.scans = [Scan(view_id=2, detections=[Detection(0, 0.1, 0.2)])]
    app.handle(Reconstructed(a_map_placing(0)))

    assert told == []


def test_live_rebuilds_wait_a_second_by_default():
    """Every LED a rebuild kept the camera flickering in and out of the map."""
    assert MMState().reconstruct_delay == 1.0


def test_the_delay_box_only_shows_with_auto_on(app):
    app.render()
    assert app.sidebar.reconstruction.reconstruct_delay_text.visible is True

    app.state.auto_reconstruct = False
    app.render()
    assert app.sidebar.reconstruction.reconstruct_delay_text.visible is False


# ----------------------------------------------- the camera, across projects


@pytest.mark.parametrize("change", ["started", "opened"])
def test_changing_project_puts_the_camera_down(app, monkeypatch, change):
    from marimapper.ui import project as projects

    monkeypatch.setattr(projects, "load", lambda name: {})
    asked = []
    monkeypatch.setattr(
        app.cameras, "refresh", lambda: asked.append(app.cameras.wanted())
    )
    app.state.camera_connected = True
    app.state.camera_dark = True

    if change == "started":
        app.projects.started("fresh")
    else:
        app.projects.opened("elsewhere")

    assert app.state.camera_connected is False
    assert app.state.camera_dark is False
    assert asked == [None], "the refresh was not asked to close it"


# ------------------------------------------------- how fast a scan is going


@pytest.mark.parametrize(
    "seconds, said",
    [(0, "0s"), (45, "45s"), (185, "3m 05s"), (3720, "1h 02m")],
)
def test_durations_read_as_people_say_them(seconds, said):
    from marimapper.ui.scan_control import duration

    assert duration(seconds) == said


def test_the_speed_and_time_left_come_from_the_scan_so_far():
    from marimapper.ui.scan_control import scan_speed

    # 20 of 100 in 10 seconds: 2 a second, 80 left, 40 seconds
    assert scan_speed(20, 100, 10.0) == "**2.0** LEDs/s, about **40s** left"


def test_there_is_no_speed_before_the_first_led():
    from marimapper.ui.scan_control import scan_speed

    assert scan_speed(0, 100, 3.0) == "Starting..."


def test_the_scan_says_how_fast_it_is_going(app):
    # started long ago, so the rate is tiny but real
    capturing(app, leds="0-3", started_at=0.0)

    app.handle(Detected(0, found=True, view_id=0, point=(0.1, 0.2)))
    app.handle(Detected(1, found=False))
    app.render()  # the only thing that writes to the sidebar

    assert "LEDs/s" in app.sidebar.scan_control.scan_speed.content
    assert "left" in app.sidebar.scan_control.scan_speed.content


def test_the_speed_only_shows_while_scanning(app):
    app.state.scan_stage = "running"
    app.render()
    assert app.sidebar.scan_control.scan_speed.visible is True

    app.state.scan_stage = "not scanning"
    app.render()
    assert app.sidebar.scan_control.scan_speed.visible is False


# ------------------------------------------------- filling gaps in the strip


def asked_to_fill(app) -> list:
    """What each reconstruction was asked to fill with: (max fill, max error)."""
    sent = []
    a_project_with_two_scans(app)
    app.pipeline.reconstruct = lambda request, camera_model=None: sent.append(
        (request.interpolation_max_fill, request.interpolation_max_error)
    )
    return sent


def test_the_spacing_error_reaches_the_reconstruction(app):
    sent = asked_to_fill(app)
    app.state.led_fill = 4
    app.state.interpolation_max_error = 0.35

    app.mapping.reconstruct_now()

    assert sent == [(4, 0.35)]


def test_the_gap_shape_reaches_the_reconstruction(app):
    sent = []
    a_project_with_two_scans(app)
    app.pipeline.reconstruct = lambda request, camera_model=None: sent.append(
        request.gap_shape
    )
    app.state.gap_shape = "curved"

    app.mapping.reconstruct_now()

    assert sent == ["curved"]


def test_gaps_are_filled_straight_unless_asked(app):
    assert app.state.gap_shape == "straight"
    assert app.sidebar.reconstruction.gap_shape_dropdown.value == "Straight"


def test_gap_filling_off_fills_no_gap_whatever_the_box_says(app):
    sent = asked_to_fill(app)
    app.state.led_fill = 4
    app.state.gap_filling = False

    app.mapping.reconstruct_now()

    assert sent[-1][0] == 0


def test_gaps_are_filled_unless_turned_off(app):
    app.render()

    assert app.state.gap_filling is True
    assert app.sidebar.reconstruction.gap_filling_checkbox.value is True


def test_gap_filling_off_hides_its_options(app):
    panel = app.sidebar.reconstruction

    app.state.gap_filling = False
    app.render()
    assert [option.visible for option in panel.gap_options()] == [False] * 3
    assert panel.gap_filling_checkbox.value is False

    app.state.gap_filling = True
    app.render()
    assert [option.visible for option in panel.gap_options()] == [True] * 3


def test_minus_one_is_no_limit_for_both(app):
    """Handed through as -1, the gap filling would fill nothing at all."""
    from marimapper.ui.mapping import NO_LIMIT_ERROR, NO_LIMIT_FILL

    sent = asked_to_fill(app)
    app.state.led_fill = -1
    app.state.interpolation_max_error = -1

    app.mapping.reconstruct_now()

    assert sent == [(NO_LIMIT_FILL, NO_LIMIT_ERROR)]


def test_the_spacing_error_box_shows_the_project_s_value(app):
    app.state.interpolation_max_error = 0.4

    app.render()

    assert app.sidebar.reconstruction.spacing_error_number.value == 0.4


def test_both_boxes_say_minus_one_is_no_limit(app):
    for handle in (
        app.sidebar.reconstruction.gap_fill_number,
        app.sidebar.reconstruction.spacing_error_number,
    ):
        assert "-1 is no limit" in handle.hint


def test_the_view_folder_shows_the_project_s_choices(app):
    app.state.show_strips = False
    app.state.camera_scale = 2.0

    app.render()

    panel = app.sidebar.reconstruction
    assert panel.view_checkboxes["show_strips"].value is False
    assert panel.camera_scale_slider.value == 2.0


def test_a_scale_typed_out_of_range_is_kept_in_it(app):
    from types import SimpleNamespace

    slider = app.sidebar.reconstruction.camera_scale_slider
    slider.value = 0.0
    for callback in slider._impl.update_cb:
        callback(SimpleNamespace(client=object(), target=slider))

    assert app.state.camera_scale == 0.1


def test_led_size_is_in_the_view_folder_and_reaches_the_scene(app):
    from types import SimpleNamespace

    slider = app.sidebar.reconstruction.led_size_slider
    assert slider.value == 0.3
    slider.value = 0.6
    for callback in slider._impl.update_cb:
        callback(SimpleNamespace(client=object(), target=slider))

    assert app.state.led_size == 0.6
    assert app.scene_feed.shown().led_size == 0.6


def test_strip_size_reaches_the_scene_and_greys_out_with_strips_off(app):
    from types import SimpleNamespace

    slider = app.sidebar.reconstruction.strip_size_slider
    assert slider.value == 0.1
    slider.value = 0.4
    for callback in slider._impl.update_cb:
        callback(SimpleNamespace(client=object(), target=slider))

    assert app.state.strip_size == 0.4
    assert app.scene_feed.shown().strip_size == 0.4

    app.state.show_strips = False
    app.render()
    assert slider.disabled, "no strips to size"
    app.state.show_strips = True
    app.render()
    assert not slider.disabled


def test_normals_reach_the_scene_and_their_size_greys_out_with_them_off(app):
    app.render()
    panel = app.sidebar.reconstruction
    assert panel.view_checkboxes["show_normals"].value is False
    assert panel.normal_scale_slider.disabled

    app.state.show_normals = True
    app.state.normal_scale = 2.0
    app.render()

    assert not panel.normal_scale_slider.disabled
    assert panel.normal_scale_slider.value == 2.0
    shown = app.scene_feed.shown()
    assert shown.normals and shown.normal_scale == 2.0


def test_the_view_folder_shows_what_is_drawn_then_how_big(app):
    panel = app.sidebar.reconstruction
    toggles = panel.view_checkboxes
    shown_order = [
        toggles["show_strips"],
        toggles["show_normals"],
        toggles["show_cameras"],
        toggles["show_camera_names"],
        toggles["show_floor_grid"],
        panel.led_size_slider,
        panel.strip_size_slider,
        panel.normal_scale_slider,
        panel.camera_scale_slider,
        panel.label_scale_slider,
    ]

    orders = [handle.order for handle in shown_order]
    assert orders == sorted(orders)


def test_post_processing_offers_fill_gaps_then_its_shape(app):
    panel = app.sidebar.reconstruction
    shown_order = [
        panel.gap_filling_checkbox,
        panel.gap_shape_dropdown,
        panel.gap_fill_number,
        panel.spacing_error_number,
    ]

    orders = [handle.order for handle in shown_order]
    assert orders == sorted(orders)


def test_cameras_off_greys_out_what_only_cameras_have(app):
    panel = app.sidebar.reconstruction
    app.state.show_cameras = False
    app.render()
    assert panel.view_checkboxes["show_camera_names"].disabled
    assert panel.camera_scale_slider.disabled
    assert panel.label_scale_slider.disabled

    app.state.show_cameras = True
    app.state.show_camera_names = False
    app.render()
    assert not panel.view_checkboxes["show_camera_names"].disabled
    assert not panel.camera_scale_slider.disabled
    assert panel.label_scale_slider.disabled, "no names to scale"


def test_the_scene_is_drawn_as_the_view_folder_says(app):
    app.state.show_strips = False
    app.state.label_scale = 1.5

    shown = app.scene_feed.shown()

    assert shown.strips is False
    assert shown.cameras is True
    assert shown.label_scale == 1.5


# ---------------------------------- the sidebar is only written by render()


def test_a_scan_in_flight_is_drawn_from_its_capture(app):
    capturing(app, leds="0-3")
    app.state.scan_stage = "running"
    app.handle(Detected(0, found=True, view_id=0, point=(0.1, 0.2)))
    app.handle(Detected(1, found=False))

    app.render()

    assert app.sidebar.scan_control.scan_progress.leds == [0, 1, 2, 3]
    assert app.sidebar.scan_control.scan_progress.data == {0: True, 1: False}


def test_a_finished_scan_puts_the_strip_back_to_grey(app):
    """Ready for the next; the Scans tab and the toast say what it found."""
    capturing(app, leds="0-3")
    app.handle(Detected(0, found=True, view_id=0, point=(0.1, 0.2)))
    app.handle(Detected(1, found=False))

    app.handle(ScanFinished(view_id=0, kept=True))
    app.render()

    assert app.capture is None
    assert app.sidebar.scan_control.scan_progress.data == {}


def test_a_detection_asks_for_a_redraw(app):
    """The capture is not the state, so nothing else would say so."""
    capturing(app)
    app.state.redrawn()

    app.handle(Detected(0, found=True, view_id=0, point=(0.1, 0.2)))

    assert app.state.dirty()


def test_a_failed_reconstruction_keeps_the_last_map_and_says_so(app):
    """It used to leave the status on Reconstructing for good."""
    from marimapper.events import ReconstructFailed

    said = []
    app.say = lambda message, error=False: said.append((message, error))
    sent = scanning_live(app)
    found(app, 0)
    app.mapping.reconstruct_live()
    last = app.mapping.leds_3d = placed_led(0)

    app.handle(ReconstructFailed("ValueError: no"))

    assert app.mapping.leds_3d is last
    app.settle()
    assert app.state.reconstructing is False
    assert said == [("Reconstruction failed: ValueError: no", True)]

    found(app, 1)
    app.state.reconstruct_delay = 0
    app.mapping.reconstruct_live()
    assert len(sent) == 2, "live reconstruction stopped after the failure"


def test_a_browser_leaving_takes_only_its_own_question(app, questions):
    """Everyone else is still being asked; the one that left is asked again."""
    a_scan_that_ended(app, stopped=True)
    app.browser_arrived("one")
    app.browser_arrived("another")

    app.browser_left("one")

    assert app.state.scan_undecided, "the question was taken down for everyone"
    app.browser_arrived("one")
    assert [client for client, *_ in questions].count("one") == 2


# ------------------------------------------------- uploading the map


class Controller:
    """A connected pipeline whose driver takes a map."""

    def __init__(self, connected=True, takes_a_map=True):
        self._connected = connected
        self._takes = takes_a_map
        self.sent = []

    def connected(self):
        return self._connected

    def can_upload_map(self):
        return self._connected and self._takes

    def upload_map(self, positions):
        self.sent.append(positions)

    def poll(self):
        return []

    def reconstructing(self):
        return False


def ready_to_upload(app, **controller):
    app.projects.started("upload")
    app.pipeline = Controller(**controller)
    app.state.backend = app.state.upload_to = "Pixelblaze"
    app.state.backend_connected = app.pipeline.connected()
    app.mapping.show_map(LedMap.of({0: (1.0, 2.0, 3.0)}))
    return app.pipeline


def test_choosing_a_driver_that_takes_a_map_offers_the_upload(app):
    app.led_backend.choose("Pixelblaze")
    assert app.state.upload_to == "Pixelblaze"

    app.led_backend.choose("None")
    assert app.state.upload_to == ""


def test_the_map_is_uploaded_as_shown(app):
    """Straightened by the handle, as the exports are."""
    controller = ready_to_upload(app)
    app.state.map_transform = Transform(position=(10.0, 0.0, 0.0))

    app.led_backend.upload_map()
    app.settle()
    assert app.state.uploading_map is True, "the button says it is busy"
    app.jobs.wait()

    assert controller.sent == [{0: (11.0, 2.0, 3.0)}]


def test_an_upload_is_refused_mid_scan(app):
    ready_to_upload(app)
    app.state.scan_stage = "running"

    with pytest.raises(PipelineError, match="scan"):
        app.led_backend.upload_map()


def test_an_upload_is_refused_with_nothing_connected(app):
    ready_to_upload(app, connected=False)

    with pytest.raises(PipelineError, match="Connect"):
        app.led_backend.upload_map()


def test_an_upload_is_refused_with_no_map(app):
    ready_to_upload(app)
    app.mapping.show_map(LedMap.empty())

    with pytest.raises(PipelineError, match="reconstructed"):
        app.led_backend.upload_map()


def test_a_second_press_while_uploading_sends_nothing_more(app):
    controller = ready_to_upload(app)
    app.led_backend.upload_map()

    app.led_backend.upload_map()
    app.jobs.wait()

    assert len(controller.sent) == 1


def test_the_controllers_answer_frees_the_button_and_says_so(app):
    controller = ready_to_upload(app)
    said = []
    app.say = lambda message, error=False: said.append(message)
    app.state.upload_to = "Pixelblaze"

    app.led_backend.upload_map()
    app.jobs.wait()
    app.tick()
    app.settle()
    assert app.state.uploading_map is False

    def refuses(_positions):
        raise PipelineError("no epe")

    controller.upload_map = refuses
    app.led_backend.upload_map()
    app.jobs.wait()
    app.tick()
    app.settle()
    assert app.state.uploading_map is False
    assert said[-1] == "Map upload failed: no epe"


def says_why(button, why: str) -> bool:
    """A greyed-out map button ends with its reason in brackets; a ready one
    has none. The wording is the sidebar's, so this asks only which reason."""
    if not why:
        return not button.label.endswith(")")
    return button.label.endswith(f"({why})")


def test_backend_export_greys_out_and_says_why_for_a_driver_without_map_methods(app):
    from marimapper.ui.sidebar import NO_BACKEND, NOT_SUPPORTED

    for name, why in (("", NO_BACKEND), ("WLED", NOT_SUPPORTED)):
        app.state.backend = name
        app.led_backend.choose(name)
        app.render()

        for button in (app.sidebar.download_map_button, app.sidebar.upload_map_button):
            assert button.visible is True
            assert button.disabled is True
            assert says_why(button, why)
            assert name in button.label, "named after the backend chosen"


def test_a_saved_backend_not_offered_this_run_counts_as_none(app):
    """A project saved with a custom driver, started without --custom-backend."""
    app.state.backend = "bench_backend"
    app.led_backend.choose("bench_backend")
    app.render()

    from marimapper.ui.sidebar import NO_BACKEND

    sidebar = app.sidebar
    assert says_why(sidebar.download_map_button, NO_BACKEND)
    assert says_why(sidebar.upload_map_button, NO_BACKEND)
    assert "bench_backend" not in sidebar.upload_map_button.label


def test_a_custom_driver_exports_under_backend_export(app, tmp_path, monkeypatch):
    from marimapper.backends import backend_utils
    from marimapper.ui.sidebar import NOT_SUPPORTED

    monkeypatch.setattr(backend_utils, "BACKENDS", backend_utils.BACKENDS)
    monkeypatch.setattr(backend_utils, "BY_NAME", backend_utils.BY_NAME)
    strip = tmp_path / "bench_backend.py"
    strip.write_text(SIMULATED_STRIP)
    backend_utils.use_custom_backend(strip)

    app.state.backend = "bench_backend"
    app.led_backend.choose("bench_backend")
    app.render()

    assert says_why(app.sidebar.upload_map_button, NOT_SUPPORTED)
    assert "bench_backend" in app.sidebar.upload_map_button.label


def test_backend_export_says_why_the_chosen_drivers_map_buttons_are_greyed(app):
    app.state.backend = "Pixelblaze"
    app.led_backend.choose("Pixelblaze")
    app.render()

    from marimapper.ui.sidebar import NO_MAP, NOT_CONNECTED

    sidebar = app.sidebar
    assert says_why(sidebar.download_map_button, NO_MAP)
    assert sidebar.download_map_button.disabled
    assert says_why(sidebar.upload_map_button, NOT_CONNECTED)
    assert sidebar.upload_map_button.disabled

    app.state.backend_connected = True
    app.render()
    assert says_why(sidebar.upload_map_button, NO_MAP)

    app.mapping.show_map(LedMap.of({0: (1.0, 2.0, 3.0)}))
    app.render()
    for button in (sidebar.download_map_button, sidebar.upload_map_button):
        assert not button.disabled
        assert says_why(button, "")
        assert "Pixelblaze" in button.label


def test_download_map_asks_for_the_chosen_drivers_map(app):
    from marimapper.backends.backend_utils import BY_NAME
    from marimapper.ui.sidebar import download_kind

    app.state.backend = "Pixelblaze"
    assert download_kind(app.state) == BY_NAME["Pixelblaze"].download_label()
    app.state.backend = ""
    assert download_kind(app.state) == ""


# ----------------------------------------- choosing the camera, and losing it


class Opens:
    """A pipeline whose cameras open, until told one is missing."""

    def __init__(self):
        self.open = None
        self.missing = set()

    def open_camera(self, spec):
        self.open = None
        if spec is not None and spec.device in self.missing:
            raise PipelineError(f"Could not open camera {spec.device}: not there")
        self.open = spec.device if spec else None

    def live_device(self):
        return self.open

    def camera_controls_exposure(self):
        return True

    def camera_exposure_ms(self):
        return None

    def poll(self):
        return []

    def reconstructing(self):
        return False

    def forget_reconstruction(self):
        pass


def with_cameras(app, *plugged_in):
    app.pipeline = Opens()
    app.state.available_cameras = tuple((i, f"camera {i}") for i in plugged_in)
    return app.pipeline


def settled(app):
    app.jobs.wait()
    app.tick()


def test_choosing_a_camera_waits_for_connect(app):
    """Like the backend: choose it, set it up, then Connect."""
    pipeline = with_cameras(app, 0, 1)

    app.choose_camera(WEBCAM, 1)
    settled(app)

    assert pipeline.open is None
    assert app.state.camera.device == 1
    assert app.state.camera_connected is False


def test_connect_opens_the_chosen_camera(app):
    pipeline = with_cameras(app, 0, 1)
    app.choose_camera(WEBCAM, 1)

    app.connect_camera()
    settled(app)

    assert pipeline.open == 1
    assert app.state.camera_opening, "Disconnect is offered before any picture"

    app.cameras.saw_a_picture()

    assert app.state.camera_up()


def test_a_frame_after_disconnect_leaves_the_preview_grey(app):
    import cv2

    from marimapper.ui.camera_panel import placeholder
    from marimapper.events import Frame

    app.tick()
    app.state.camera_connected = False  # Disconnect pressed; the close under way
    jpeg = cv2.imencode(".jpg", np.full((48, 64, 3), 255, np.uint8))[1].tobytes()

    app.handle(Frame(jpeg))

    assert (app.camera_panel._preview.image == placeholder()).all()


def test_disconnect_puts_it_down_and_keeps_the_choice(app):
    pipeline = with_cameras(app, 0)
    app.choose_camera(WEBCAM, 0)
    app.connect_camera()
    settled(app)

    app.disconnect_camera()
    settled(app)

    assert pipeline.open is None
    assert (app.state.camera.source, app.state.camera.device) == (WEBCAM, 0)


def test_choosing_none_puts_it_down(app):
    pipeline = with_cameras(app, 0)
    app.choose_camera(WEBCAM, 0)
    app.connect_camera()
    settled(app)

    app.choose_camera(NO_CAMERA)
    settled(app)

    assert pipeline.open is None
    assert app.state.camera.source == NO_CAMERA


def test_a_camera_that_will_not_open_says_why_and_stays_chosen(app):
    said = said_by(app)
    pipeline = with_cameras(app, 0)
    pipeline.missing.add(0)
    app.choose_camera(WEBCAM, 0)

    app.connect_camera()
    settled(app)

    assert said == [("Could not open camera 0: not there", True)]
    assert (app.state.camera.source, app.state.camera.device) == (WEBCAM, 0)
    assert app.state.camera_connected is False
    assert app.state.camera_opening is False, "the button is not left saying busy"


def test_opening_a_project_chooses_its_camera_but_waits_for_connect(app, monkeypatch):
    """Webcam numbers shift between sessions: someone who can see presses Connect."""
    from marimapper.ui import project as projects

    pipeline = with_cameras(app, 0, 1)
    app.choose_camera(WEBCAM, 0)
    app.connect_camera()
    settled(app)
    monkeypatch.setattr(
        projects, "load", lambda name: {"camera": {"source": WEBCAM, "device": 1}}
    )

    app.projects.opened("before")
    settled(app)

    assert pipeline.open is None, "the last project's camera was left open"
    assert app.state.camera.device == 1
    assert app.state.camera_connected is False


def test_a_project_whose_camera_is_not_plugged_in_keeps_it_chosen(app, monkeypatch):
    """Listed as not found, so plugging it in and pressing Connect is enough."""
    from marimapper.ui import project as projects

    pipeline = with_cameras(app, 0)
    monkeypatch.setattr(
        projects, "load", lambda name: {"camera": {"source": WEBCAM, "device": 3}}
    )

    app.projects.opened("before")
    settled(app)

    assert (app.state.camera.source, app.state.camera.device) == (WEBCAM, 3)
    assert pipeline.open is None


def test_a_project_on_a_stream_keeps_its_address_for_connect(app, monkeypatch):
    from marimapper.ui import project as projects

    pipeline = with_cameras(app)
    url = "http://192.168.1.20:8080/video"
    monkeypatch.setattr(
        projects, "load", lambda name: {"camera": {"source": "stream", "address": url}}
    )

    app.projects.opened("before")
    settled(app)
    assert pipeline.open is None

    app.connect_camera()
    settled(app)

    assert pipeline.open == url


def test_a_new_project_starts_with_no_camera(app):
    with_cameras(app, 0)

    app.projects.started("fresh")

    assert app.state.camera.source == NO_CAMERA


def test_losing_the_camera_stops_the_scan_and_asks_for_one(app):
    from marimapper.events import CameraLost

    said = []
    app.say = lambda message, error=False: said.append((message, error))
    with_cameras(app, 0)
    app.state.camera = app.state.camera.chose(WEBCAM, 0)
    app.state.camera_connected = True
    app.state.scan_stage = "running"
    capturing(app)

    app.handle(CameraLost("Failed to read image"))

    assert app.state.scanning is False
    assert app.capture is None, "the scan was not stopped"
    assert app.state.camera_connected is False
    # the numbers shift as a webcam goes: its old one may be another camera now
    assert app.state.camera.source == NO_CAMERA
    assert said and said[0][1] is True and "Failed to read image" in said[0][0]


def test_the_camera_list_is_kept_up_to_date_but_not_mid_scan(app):
    app.camera_watcher.cameras = ((0, "camera 0"), (5, "camera 5"))

    app.state.scan_stage = "running"
    app.tick()
    assert app.camera_watcher.paused is True

    app.state.scan_stage = "not scanning"
    app.tick()
    assert app.camera_watcher.paused is False
    assert app.state.available_cameras == ((0, "camera 0"), (5, "camera 5"))


# --------------------------------------------------------------- the backend


def test_a_new_project_starts_on_choose_your_backend(app):
    from marimapper.ui import backends

    app.projects.started("fresh")
    app.render()

    assert app.state.backend == ""
    assert app.sidebar.backend_dropdown.value == backends.CHOOSE
    assert app.sidebar.led_driver_connect.disabled, "nothing to connect to"


def test_connecting_with_no_backend_chosen_says_so(app):
    app.projects.started("fresh")

    with pytest.raises(PipelineError, match="Choose a backend"):
        app.led_backend.connect()


def test_no_pretend_driver_is_offered(app):
    from marimapper.backends import backend_utils

    assert "Dummy" not in backend_utils.BY_NAME
    assert "None" not in backend_utils.BY_NAME


# ----------------------------------------------------- saving, but not too often


def counting_saves(app, monkeypatch) -> list:
    from marimapper.ui import project as projects

    saved = []
    monkeypatch.setattr(projects, "save", lambda name, contents: saved.append(name))
    app.state.name = "proj"
    return saved


def test_a_run_of_setting_changes_is_one_save(app, monkeypatch):
    """A dragged slider is dozens of changes a second."""
    saved = counting_saves(app, monkeypatch)

    for threshold in range(100, 130):
        app.configure.set_threshold(threshold)
        app.tick()

    assert saved == [], "it saved on every change"

    app.projects._save_due_at = time.time() - 1  # two seconds on
    app.tick()
    assert saved == ["proj"]


def test_a_save_soon_is_not_put_off_by_more_changes(app, monkeypatch):
    """A cap, not a delay that restarts."""
    counting_saves(app, monkeypatch)
    app.configure.set_threshold(100)
    app.tick()
    due = app.projects._save_due_at
    assert due is not None, "the change was not noticed"

    app.configure.set_threshold(101)
    app.tick()

    assert app.projects._save_due_at == due


def test_saving_now_includes_what_was_waiting(app, monkeypatch):
    saved = counting_saves(app, monkeypatch)
    app.configure.set_threshold(100)

    app.projects.save()
    app.tick()

    assert saved == ["proj"], "the waiting save went out again"


# ------------------------------------------- what a project switch leaves


# ----------------------------------------------- who each event goes to


def test_every_event_the_pipeline_sends_has_somewhere_to_go(app):
    """A new event type with no handler would raise on the loop."""
    import typing

    from marimapper import events as pipeline_events

    assert set(typing.get_args(pipeline_events.Event)) == set(app._handlers)


def test_losing_the_backend_mid_scan_stops_the_scan_too(app):
    """The flag and the capture go together, whichever way it stops."""
    app.state.scan_stage = "running"
    capturing(app)

    app.led_backend.disconnected(None)

    assert app.state.scanning is False
    assert app.capture is None


# ------------------------------------- the button and the verb agree


def test_an_unconfigured_camera_cannot_scan_even_from_a_queued_click(app):
    """The button is greyed out for it; the verb used to let it through."""
    configurable(app)
    assert app.state.camera.prepared is False

    with pytest.raises(PipelineError, match="Configure the camera"):
        app.scanning.begin()


def test_configure_will_not_open_with_nothing_connected(app):
    """The button is greyed out for it; the dialogue used to open anyway."""
    app.state.name = "proj"

    with pytest.raises(PipelineError, match="Connect to a backend"):
        app.configure.start(a_browser())

    assert app.configure.is_open() is False


@pytest.mark.parametrize(
    "why_not, button",
    [
        ("why_not_scan", "scan_control.scan_button"),
        ("why_not_upload", "upload_map_button"),
    ],
)
def test_a_button_is_greyed_out_exactly_when_its_verb_would_refuse(
    app, why_not, button
):
    configurable(app)
    for prepared in (False, True):
        app.cameras.change(prepared=prepared)
        app.sidebar.render(app.state, False)
        refuses = bool(getattr(app.state, why_not)())
        handle = app.sidebar
        for name in button.split("."):
            handle = getattr(handle, name)
        assert handle.disabled is refuses


# --------------------------------------- driver settings live in the project


def test_what_is_typed_into_a_driver_is_kept_with_the_project(app):
    app.projects.started("rig")
    app.led_backend.choose("WLED")

    app.led_backend._settings_changed({"server": "192.168.1.50"})

    assert app.state.backend_settings == {"WLED": {"server": "192.168.1.50"}}
    assert "backend_settings" in app.state.to_json()


def test_typing_into_the_panel_keeps_it_and_asks_for_a_save(app):
    """Through the widget itself, as a person in a browser would."""
    app.projects.started("rig")
    app.led_backend.choose("WLED")
    (server,) = app.led_backend.ui.handles.values()

    server.value = "192.168.1.50"
    app.state.take_project_changed()
    event = type("Event", (), {"client": "a browser", "target": server})()
    for callback in server._impl.update_cb:
        callback(event)

    assert app.state.backend_settings["WLED"] == {"server": "192.168.1.50"}
    assert app.state.take_project_changed(), "nothing will save it"


def test_our_own_writes_to_the_panel_are_not_a_change(app):
    app.projects.started("rig")
    app.led_backend.choose("WLED")
    (server,) = app.led_backend.ui.handles.values()

    event = type("Event", (), {"client": None, "target": server})()
    for callback in server._impl.update_cb:
        callback(event)

    assert app.state.backend_settings == {}


def test_a_project_opens_with_its_driver_settings_filled_in(app, monkeypatch):
    monkeypatch.setattr(
        project,
        "load",
        lambda name: {
            "backend": "ArtNet",
            "backend_settings": {
                "ArtNet": {"server": "10.0.0.7", "fixture_count": 300}
            },
        },
    )

    app.projects.opened("rig")

    values = app.led_backend.ui.values()
    assert values["server"] == "10.0.0.7"
    assert values["fixture_count"] == 300
    assert values["base_universe"] == 0, "an unsaved one keeps its default"


def test_trying_another_driver_and_coming_back_keeps_what_was_typed(app):
    app.projects.started("rig")
    app.led_backend.choose("WLED")
    app.led_backend._settings_changed({"server": "192.168.1.50"})

    app.led_backend.choose("Pixelblaze")
    app.led_backend.choose("WLED")

    assert app.led_backend.ui.values() == {"server": "192.168.1.50"}


def test_a_saved_setting_of_the_wrong_kind_falls_back_to_the_default():
    """A number where text is wanted, or a checkbox's True for a port."""
    from marimapper.ui.settings import Setting, starting_value

    port = Setting("port", "Port", default=7890)
    server = Setting("server", "Server", default="4.3.2.1")

    assert starting_value(port, {"port": True}) == 7890
    assert starting_value(port, {"port": "7891"}) == 7890
    assert starting_value(port, {"port": 7891}) == 7891
    assert starting_value(server, {"server": 5}) == "4.3.2.1"


def test_connecting_without_a_camera_points_at_the_camera_panel(app):
    said = []
    app.say = lambda message, error=False: said.append(message)

    app.led_backend.connected(False, None)

    assert "Line up" not in said[-1]
    assert "Camera" in said[-1]


# --------------------------------------------------------------- the CLI


def test_version_prints_and_exits(capsys):
    from marimapper.ui.app import parse_args

    with pytest.raises(SystemExit) as stopped:
        parse_args(["--version"])

    assert stopped.value.code == 0
    assert capsys.readouterr().out.startswith("marimapper ")


def test_a_custom_backend_that_isn_t_a_file_stops_it_at_once(tmp_path, capsys):
    from marimapper.ui.app import parse_args

    for missing in (tmp_path / "nope.py", tmp_path):  # nothing there, a folder
        with pytest.raises(SystemExit) as stopped:
            parse_args(["--custom-backend", str(missing)])
        assert stopped.value.code == 2
        assert "there is no file at" in capsys.readouterr().err


def test_a_custom_backend_file_is_taken(tmp_path):
    from marimapper.ui.app import parse_args

    file = tmp_path / "my_rig.py"
    file.write_text("")
    assert parse_args(["--custom-backend", str(file)]).custom_backend == file


def test_an_import_from_without_maps_stops_it_at_once(tmp_path, capsys):
    from marimapper.ui.app import parse_args

    empty = tmp_path / "empty"
    empty.mkdir()
    (empty / "notes.csv").write_text("not,a,map")
    not_a_folder = tmp_path / "led_map_2d_0.csv"
    not_a_folder.write_text("index,u,v\n0,0.1,0.1")
    for where, said in (
        (tmp_path / "nowhere", "is not a directory"),
        (not_a_folder, "is not a directory"),
        (empty, "No 2D maps in"),
    ):
        with pytest.raises(SystemExit) as stopped:
            parse_args(["--import-from", str(where)])
        assert stopped.value.code == 2
        assert said in capsys.readouterr().err


def test_an_import_from_with_maps_is_taken(tmp_path):
    from marimapper.ui.app import parse_args

    maps = some_maps(tmp_path)
    assert parse_args(["--import-from", str(maps)]).import_from == maps


def test_verbose_is_off_unless_asked_for():
    from marimapper.ui.app import parse_args

    assert parse_args([]).verbose is False
    assert parse_args(["-v"]).verbose is True


class Launched:
    """MarimapperUI as main() drives it: ticks until Ctrl-C, then shuts down."""

    made = []

    def __init__(self, import_from=None):
        self.import_from = import_from
        self.done = []
        self.ticks = 0
        self.projects = SimpleNamespace(save=lambda: self.done.append("saved"))
        self.camera_watcher = SimpleNamespace(
            stop=lambda: self.done.append("watcher stopped")
        )
        self.pipeline = SimpleNamespace(close=lambda: self.done.append("closed"))
        Launched.made.append(self)

    def open_in_browser(self):
        self.done.append("opened")

    def tick(self):
        self.ticks += 1
        if self.ticks == 3:
            raise KeyboardInterrupt


@pytest.fixture
def launched(monkeypatch):
    from marimapper.ui import app as app_module

    Launched.made = []
    monkeypatch.setattr(app_module, "MarimapperUI", Launched)
    monkeypatch.setattr(app_module, "TICK_SECONDS", 0)
    return app_module.main


def test_ctrl_c_saves_and_puts_everything_down(launched):
    launched([])

    (ui,) = Launched.made
    assert ui.ticks == 3
    assert ui.done == ["opened", "saved", "watcher stopped", "closed"]


def test_projects_and_an_import_are_passed_on(launched, tmp_path):
    maps = some_maps(tmp_path)
    launched(["--projects", str(tmp_path / "mine"), "--import-from", str(maps)])

    assert project.projects_directory() == (tmp_path / "mine").resolve()
    assert Launched.made[0].import_from == maps


def test_a_custom_backend_is_offered_before_the_ui_starts(
    launched, tmp_path, monkeypatch
):
    from marimapper.backends import backend_utils

    file = tmp_path / "strip.py"
    file.write_text("")
    offered = []
    monkeypatch.setattr(
        backend_utils,
        "use_custom_backend",
        lambda path: offered.append((path, len(Launched.made))) or "strip",
    )

    launched(["--custom-backend", str(file)])

    assert offered == [(file, 0)]


# ------------------------------------------ what goes wrong is said, not fatal


def said_by(app) -> list:
    said = []
    app.say = lambda message, error=False: said.append((message, error))
    return said


def test_a_command_that_refuses_says_why_and_the_next_still_runs(app):
    said = said_by(app)
    ran = []

    def refuses():
        raise PipelineError("not now")

    app.commands.later(refuses)
    app.commands.later(lambda: ran.append("next"))
    app.tick()

    assert said == [("not now", True)]
    assert ran == ["next"]


def test_a_command_that_breaks_is_logged_and_the_loop_carries_on(app, caplog):
    said = said_by(app)
    ran = []

    def breaks():
        raise ZeroDivisionError("oops")

    app.commands.later(breaks)
    app.commands.later(lambda: ran.append("next"))
    app.tick()

    assert ran == ["next"], "one bad command took the rest with it"
    assert said == [], "a bug is logged, not shown as if it were advice"
    assert "breaks failed" in caplog.text


def test_a_job_whose_answer_refuses_says_why(app):
    said = said_by(app)

    def then(_result, _error):
        raise PipelineError("the backend said no")

    app.jobs.start("Trying", lambda: None, then, lane=jobs.BACKEND)
    app.jobs.wait()
    app.tick()

    assert said == [("the backend said no", True)]


def test_a_job_whose_answer_breaks_is_logged_and_the_loop_carries_on(app, caplog):
    said = said_by(app)

    def then(_result, _error):
        raise KeyError("oops")

    app.jobs.start("Trying", lambda: None, then, lane=jobs.BACKEND)
    app.jobs.wait()
    app.tick()
    app.tick()  # and the loop is still there to tick

    assert said == []
    assert "a background job failed" in caplog.text


# ------------------------------- connecting and switching, through their jobs


SIMULATED_STRIP = """
class Backend:
    settings = [("server", "Server", "")]

    def __init__(self, server):
        self.server = server

    def set_led(self, led_index, on):
        pass
"""


def test_connecting_brings_a_real_driver_up_and_down(app, tmp_path, monkeypatch):
    """connect() -> the Connecting job -> connected(), with nothing faked."""
    from marimapper.backends import backend_utils

    monkeypatch.setattr(backend_utils, "BACKENDS", backend_utils.BACKENDS)
    monkeypatch.setattr(backend_utils, "BY_NAME", backend_utils.BY_NAME)
    strip = tmp_path / "strip.py"
    strip.write_text(SIMULATED_STRIP)
    backend_utils.use_custom_backend(strip)

    said = said_by(app)
    app.projects.started("rig")
    app.led_backend.choose("strip")
    (server,) = app.led_backend.ui.handles.values()
    server.value = "10.0.0.2"
    try:
        app.led_backend.connect()
        app.settle()
        assert app.state.connecting is True, "the button says it is busy"
        app.jobs.wait()
        app.tick()

        assert app.state.backend_connected is True
        app.settle()
        assert app.state.connecting is False
        assert "Connected to the backend" in said[-1][0]

        app.led_backend.disconnect()
        app.jobs.wait()
        app.tick()

        assert app.state.backend_connected is False
        assert app.pipeline.connected() is False
    finally:
        app.pipeline.close()


def test_a_setting_the_driver_refuses_reaches_the_browser(app):
    """ArtNet checks its counts as it is built, in the Connecting job: a
    refusal from there reaches the browser, not just the log."""
    said = said_by(app)
    app.projects.started("rig")
    app.led_backend.choose("ArtNet")
    app.led_backend.ui.handles["fixture_count"].value = -1

    app.commands.later(app.led_backend.connect)
    app.tick()
    app.jobs.wait()
    app.tick()

    assert said == [
        (
            "Could not open the LED backend: ArtNet backend failed to start as "
            f"Fixtures is -1, which is outside 0 to {MAX_LED_ID}",
            True,
        )
    ]
    app.settle()
    assert app.state.connecting is False, "the button is not left saying busy"
    assert app.state.backend_connected is False


def test_opening_a_project_saves_this_one_then_switches_once_down(app, monkeypatch):
    """load_project -> save -> disconnect job -> opened, as the splash asks."""
    saved = []
    monkeypatch.setattr(project, "save", lambda name, data: saved.append(name))
    monkeypatch.setattr(project, "load", lambda name: {"scan_range": "0-99"})
    app.state.name = "before"

    app.projects.load("after")
    app.jobs.wait()
    app.tick()

    assert saved[0] == "before", "the open project was not written out first"
    assert app.state.name == "after"
    assert app.state.scan_range == "0-99"


def test_a_new_project_saves_this_one_then_starts_once_down(app, monkeypatch):
    saved = []
    monkeypatch.setattr(project, "save", lambda name, data: saved.append(name))
    app.state.name = "before"

    app.projects.new("fresh")
    app.jobs.wait()
    app.tick()

    assert saved == ["before", "fresh"]
    assert app.state.name == "fresh"


# ------------------------------------------------ a frame, decoded once


def test_a_frame_from_the_camera_reaches_the_preview_as_rgb(app):
    import cv2

    from marimapper.events import Frame

    app.tick()  # the panel is built on the first draw
    app.state.camera_connected = True
    picture = np.zeros((48, 64, 3), dtype=np.uint8)
    picture[:, :] = (255, 0, 0)  # blue, as OpenCV orders it
    jpeg = cv2.imencode(".jpg", picture)[1].tobytes()

    app.handle(Frame(jpeg))

    shown = app.camera_panel._preview.image
    assert shown[0, 0, 2] > 200 and shown[0, 0, 0] < 50, "still in BGR"


def test_a_frame_that_will_not_decode_is_dropped(app):
    from marimapper.events import Frame

    app.tick()
    before = app.camera_panel._preview.image

    app.handle(Frame(b"not a jpeg"))

    assert app.camera_panel._preview.image is before


# ---------------------------------------------------------------- main()


def test_main_serves_until_interrupted_then_saves_and_puts_everything_down(
    monkeypatch, tmp_path
):
    from marimapper.ui import app as app_module

    happened = []

    class Interrupted:
        def __init__(self, import_from=None):
            happened.append(("built", import_from))
            self.camera_watcher = SimpleNamespace(
                stop=lambda: happened.append("watcher")
            )
            self.pipeline = SimpleNamespace(close=lambda: happened.append("closed"))
            self.projects = SimpleNamespace(save=lambda: happened.append("saved"))

        def open_in_browser(self):
            happened.append("browser")

        def tick(self):
            raise KeyboardInterrupt

    monkeypatch.setattr(app_module, "MarimapperUI", Interrupted)

    maps = some_maps(tmp_path)
    app_module.main(["--projects", str(tmp_path / "mine"), "--import-from", str(maps)])

    assert happened == [("built", maps), "browser", "saved", "watcher", "closed"]
    assert project.projects_directory() == tmp_path / "mine"


def test_an_upload_refused_as_busy_does_not_leave_the_button_saying_uploading(app):
    from marimapper.ui.jobs import Busy

    ready_to_upload(app)
    app.jobs.start(
        "Connecting", lambda: time.sleep(0.5), lambda *_: None, lane=jobs.BACKEND
    )

    with pytest.raises(Busy):
        app.led_backend.upload_map()

    app.settle()

    assert app.state.uploading_map is False
    app.jobs.wait()


def test_no_scan_starts_while_a_map_is_uploading(app):
    """Its first step would wait behind the upload and give the backend up."""
    configurable(app)
    app.cameras.change(prepared=True)
    app.state.uploading_map = True

    assert app.state.why_not_scan() == "Wait for the map upload to finish"


# ------------------------------------- any saved field changing is saved


@pytest.mark.parametrize(
    "change",
    [
        lambda app: setattr(app.state, "scan_range", "0-99"),  # a sidebar box
        lambda app: app.mapping.map_moved(Transform(position=(4.0, 0.0, 0.0))),
        lambda app: app.mapping.set_auto_reconstruct(False),
    ],
)
def test_a_setting_nobody_saves_by_hand_is_saved_within_seconds(
    app, monkeypatch, change
):
    """These used to wait for the minute's autosave."""
    saved = counting_saves(app, monkeypatch)
    app.tick()  # whatever counting_saves set up

    change(app)
    app.tick()
    app.projects._save_due_at = time.time() - 1  # two seconds on
    app.tick()

    assert "proj" in saved


def test_what_the_session_does_is_not_a_reason_to_save(app, monkeypatch):
    saved = counting_saves(app, monkeypatch)
    app.tick()
    app.projects._save_due_at = None

    app.state.scan_stage = "running"
    app.tick()

    assert app.projects._save_due_at is None
    assert saved == []


def test_opening_a_project_does_not_write_it_straight_back(app, monkeypatch):
    saved = counting_saves(app, monkeypatch)
    monkeypatch.setattr(project, "load", lambda name: {"scan_range": "0-50"})

    app.projects.opened("before")
    app.tick()

    assert app.projects._save_due_at is None
    assert saved == []


def test_a_scan_stopped_before_any_led_lit_says_so(app):
    """Not "found nothing": it never looked."""
    from marimapper.events import ScanFinished

    said = said_by(app)
    app.pipeline.abort_scan = lambda: None
    capturing(app, view_id=4)
    app.state.scan_stage = "running"

    app.scanning.stop()
    assert app.state.scan_stopping is True
    app.scanning.finished(ScanFinished(4, kept=False))

    assert said == [("06 Nov 14:03:22 was stopped before any LED lit.", False)]
    assert (app.state.scanning, app.state.scan_stopping) == (False, False)
    assert app.state.scans == []


# ------------------------------------------- a new project opens on Capture


@pytest.mark.parametrize("arrive", ["started", "opened"])
def test_a_new_or_opened_project_goes_back_to_the_capture_tab(app, monkeypatch, arrive):
    from marimapper.ui import project as projects
    from marimapper.ui.sidebar import open_capture_tab

    monkeypatch.setattr(projects, "load", lambda name: {})
    app.render()
    assert app.sidebar.capture_tab_opener.content == "", "Capture before any project"

    getattr(app.projects, arrive)("first")
    app.render()
    first = app.sidebar.capture_tab_opener.content

    getattr(app.projects, arrive)("second")
    app.render()

    assert first == open_capture_tab(1)
    assert app.sidebar.capture_tab_opener.content == open_capture_tab(2)
    assert "'Capture'" in first and "tab.click()" in first
    assert "'pointerdown'" in first, "viser 1.1's tabs choose on pointer down"


def test_the_capture_tab_is_opened_once_per_project_not_every_redraw(app):
    app.projects.started("first")
    app.render()
    shown = app.sidebar.capture_tab_opener.content

    app.state.ask_for_redraw()
    app.render()

    assert app.sidebar.capture_tab_opener.content == shown


# ------------------------------------------- what the statistics count


def test_the_statistics_count_gap_filled_and_merged_leds(app):
    """How much of the map was filled in or worked out from disagreeing cameras."""
    from marimapper.ui.ui_style import (
        GAP_FILLED_TEXT,
        MERGED_TEXT,
        RECONSTRUCTED_TEXT,
        colored_number,
    )

    app.state.scans = [Scan(view_id=0), Scan(view_id=1)]

    app.mapping.show_map(
        LedMap.of(
            {0: (0, 0, 0), 1: (1, 0, 0), 2: (2, 0, 0)},
            kinds={1: LEDInfo.INTERPOLATED, 2: LEDInfo.MERGED},
        )
    )
    app.render()

    said = app.sidebar.reconstruction.statistics.content
    assert f"{colored_number(3, RECONSTRUCTED_TEXT)} LEDs reconstructed" in said
    assert "from **2** scans" in said
    assert f"{colored_number(1, GAP_FILLED_TEXT)} gap filled" in said
    assert f"{colored_number(1, MERGED_TEXT)} conflicting" in said


def test_no_map_counts_nothing_filled_or_merged(app):
    app.mapping.show_map(LedMap.of({1: (0, 0, 0)}, kinds={1: LEDInfo.INTERPOLATED}))

    app.mapping.clear_map()

    assert (app.state.gap_filled_count, app.state.merged_count) == (0, 0)


def test_a_new_project_shows_everything():
    from marimapper.ui.state import MMState

    state = MMState()
    assert state.show_cameras and state.show_camera_names
    assert state.show_strips and state.show_floor_grid


def test_opening_an_example_copies_it_and_opens_the_copy(app):
    from marimapper.ui import project

    app.projects.open_example("glowstick")
    app.jobs.wait()
    app.tick()

    assert app.state.name == "glowstick"
    assert len(app.state.scans) == 14
    assert project.list_projects() == ["glowstick"]
