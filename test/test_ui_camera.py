"""The camera lifecycle, with a stand-in for the camera itself.

Everything here runs on the loop and decides what should happen; only open()
talks to hardware, and that is the one thing stubbed out.
"""

import time
from types import SimpleNamespace

import pytest

from marimapper.ui.cameras import Cameras
from marimapper.ui.jobs import Jobs
from marimapper.ui.pipeline_events import PipelineError
from marimapper.ui.state import (
    STREAM,
    WEBCAM,
    CameraConfig,
    MMState,
    _camera_from_json,
)


class FakePipeline:
    """Opens whatever it is asked for, unless told the device is missing."""

    def __init__(self, missing=(), controls_exposure=True):
        self.gate = None  # an open waits on this, when set: a webcam slow to open
        self.missing = set(missing)
        self.opened = []
        self.specs = []
        self._device = None
        self.controls_exposure = controls_exposure

    def open_camera(self, spec):
        if spec is not None and self.gate is not None:
            self.gate.wait(5)
        self.opened.append(spec.device if spec else None)
        self.specs.append(spec)
        self._device = None
        if spec is None:
            return
        if spec.device in self.missing:
            raise PipelineError(f"Could not open camera {spec.device}: not there")
        self._device = spec.device

    def live_device(self):
        return self._device

    def camera_controls_exposure(self):
        return self._device is None or self.controls_exposure


class Recorder:
    def __init__(self):
        self.notices = []
        self.redraws = 0
        self.saves = 0

    def notify(self, message, error=False):
        self.notices.append((message, error))

    def redraw(self):
        self.redraws += 1

    def save(self):
        self.saves += 1


def build(missing=(), device=0, connected=False, **settings):
    state = MMState()
    state.name = "proj"
    state.camera = CameraConfig(source=WEBCAM, device=device, **settings)
    state.camera_connected = connected
    pipeline = FakePipeline(missing)
    recorder = Recorder()
    # only what Cameras reaches the app for
    context = SimpleNamespace(
        state=state,
        pipeline=pipeline,
        jobs=Jobs(),
        notify_all=recorder.notify,
        redraw=recorder.redraw,
        save_soon=recorder.save,
    )
    state.take_project_changed()  # the setup above is not a change
    return Cameras(context), state, pipeline, recorder, context


def settle(context, timeout=5.0):
    """Do what the loop does: hand finished work back, and say why it failed."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        finished = context.jobs.collect()
        if finished:
            for then, result, error in finished:
                try:
                    then(result, error)
                except PipelineError as failure:
                    context.notify_all(str(failure), error=True)
            return
        time.sleep(0.01)
    raise AssertionError("the job never finished")


# -------------------------------------------------------------- connecting


def test_a_camera_nobody_asked_for_opens_nothing():
    cameras, _state, pipeline, _recorder, _context = build()

    cameras.refresh()

    assert pipeline.opened == []


def test_choosing_a_camera_does_not_open_it():
    """Like the backend: choose it, set it up, then Connect."""
    cameras, state, pipeline, _recorder, _context = build(device=0)

    cameras.choose(WEBCAM, 2)

    assert pipeline.opened == []
    assert state.camera.device == 2
    assert state.camera_connected is False


def test_connecting_opens_the_device_it_names():
    cameras, state, pipeline, _recorder, context = build(device=2)

    cameras.connect()
    settle(context)

    assert pipeline.live_device() == 2
    assert cameras.live() is True
    assert state.camera_connected is True


def test_connecting_with_no_camera_chosen_says_so():
    cameras, state, pipeline, _recorder, _context = build()
    state.camera = CameraConfig()

    with pytest.raises(PipelineError, match="Choose a camera"):
        cameras.connect()
    assert pipeline.opened == []


def test_disconnecting_puts_it_down_and_keeps_the_choice():
    cameras, state, pipeline, _recorder, context = build(device=0)
    cameras.connect()
    settle(context)

    cameras.disconnect()
    settle(context)

    assert pipeline.opened[-1] is None
    assert pipeline.live_device() is None
    assert (state.camera.source, state.camera.device) == (WEBCAM, 0)


def test_whether_it_is_connected_is_not_saved():
    """Connecting is a thing you do in a session, like the backend beside it."""
    state = MMState()
    state.camera_connected = True

    assert "camera_connected" not in state.to_json()


def test_a_camera_that_will_not_open_says_why_and_stays_chosen():
    """Still chosen with its settings, so trying again is pressing Connect."""
    cameras, state, _pipeline, recorder, context = build(missing=[0], device=0)

    cameras.connect()
    settle(context)

    assert recorder.notices == [("Could not open camera 0: not there", True)]
    assert state.camera_connected is False
    assert state.camera_opening is False
    assert (state.camera.source, state.camera.device) == (WEBCAM, 0)


def test_a_camera_that_will_not_open_is_not_asked_for_again():
    """Otherwise every refresh walks into the same minute-long failure."""
    cameras, _state, pipeline, _recorder, context = build(missing=[0], device=0)
    cameras.connect()
    settle(context)
    tried = list(pipeline.opened)

    cameras.refresh()

    assert pipeline.opened == tried


def test_connecting_again_tries_again():
    cameras, _state, pipeline, _recorder, context = build(missing=[0], device=0)
    cameras.connect()
    settle(context)
    pipeline.missing.clear()  # plugged in now

    cameras.connect()
    settle(context)

    assert pipeline.live_device() == 0


# ----------------------------------------------------------------- the device


def test_the_device_number_is_an_ordinary_saved_setting():
    cameras, state, _pipeline, recorder, _context = build(device=0)

    cameras.choose(WEBCAM, 3)

    assert state.camera.device == 3
    assert state.take_project_changed(), "nothing will save it"
    assert "camera" in state.to_json()


def test_choosing_another_camera_puts_the_open_one_down():
    """What is open is always what is chosen; Connect opens the new one."""
    cameras, state, pipeline, _recorder, context = build(device=0)
    cameras.connect()
    settle(context)

    cameras.choose(WEBCAM, 1)
    settle(context)

    assert pipeline.live_device() is None
    assert state.camera_connected is False

    cameras.connect()
    settle(context)

    assert pipeline.live_device() == 1


def test_changing_the_device_keeps_how_the_camera_sees():
    """It is the same camera: losing its tuning to a renumber would be absurd."""
    cameras, state, _pipeline, _recorder, _context = build(
        device=0, exposure=-4, threshold=200
    )

    cameras.choose(WEBCAM, 1)

    assert (state.camera.exposure, state.camera.threshold) == (-4, 200)


# ---------------------------------------------------------------- settings


def test_changing_a_setting_keeps_the_device():
    cameras, state, _pipeline, recorder, _context = build(device=0)

    cameras.change(threshold=200)

    assert state.camera.device == 0
    assert state.camera.threshold == 200
    assert state.take_project_changed(), "nothing will save it"


def test_changing_a_setting_does_not_reopen_the_camera():
    """Threshold and exposure reach the open camera; only the device moves it."""
    cameras, _state, pipeline, _recorder, context = build(device=0)
    cameras.connect()
    settle(context)
    before = list(pipeline.opened)

    cameras.change(threshold=200)

    assert pipeline.opened == before


# ----------------------------------------------------------------- refresh


def test_a_connected_backend_does_not_stop_the_camera_opening():
    """Connecting brings up the LED driver and leaves the camera alone."""
    cameras, state, pipeline, _recorder, context = build(device=0)
    state.backend_connected = True
    state.backend_leds = 600

    cameras.connect()
    settle(context)

    assert pipeline.live_device() == 0


def test_refresh_stands_aside_mid_scan():
    """The camera is part way through a sweep; reopening it would break it."""
    cameras, state, pipeline, _recorder, _context = build(device=0, connected=True)
    state.scanning = True

    cameras.refresh()

    assert pipeline.opened == []


# ------------------------------------- whether its exposure can be set at all


def test_a_camera_that_ignores_exposure_is_recorded_as_such():
    cameras, state, pipeline, _recorder, context = build()
    pipeline.controls_exposure = False

    cameras.connect()
    settle(context)

    assert state.camera_controls_exposure is False


def test_putting_it_down_forgets_what_it_could_not_do():
    """The next camera opened may well be able to."""
    cameras, state, pipeline, _recorder, context = build()
    pipeline.controls_exposure = False
    cameras.connect()
    settle(context)

    cameras.disconnect()
    settle(context)

    assert state.camera_controls_exposure is True


# ------------------------------------------------- a webcam's size and format


def test_a_webcam_starts_at_640x480_in_whatever_format_it_picks():
    """Nobody has to fill these in to get going."""
    camera = CameraConfig(source=WEBCAM, device=0)

    assert camera.capture() == ((640, 480), None)


def test_a_project_saved_before_sizes_existed_asks_for_640x480():
    camera = _camera_from_json({"source": WEBCAM, "device": 0})

    assert (camera.width, camera.height, camera.fourcc) == (640, 480, "Auto")


def test_connecting_asks_the_webcam_for_its_size_and_format():
    cameras, _state, pipeline, _recorder, context = build(
        device=0, width=3840, height=2160, fourcc="MJPG"
    )

    cameras.connect()
    settle(context)

    spec = pipeline.specs[-1]
    assert (spec.resolution, spec.fourcc) == ((3840, 2160), "MJPG")


def test_a_stream_is_asked_for_neither():
    """Its size and format are set wherever it is streamed from."""
    camera = CameraConfig(source=STREAM, address="http://cam.local/video")

    assert camera.capture() == (None, None)


def test_a_size_is_an_ordinary_saved_setting():
    cameras, state, _pipeline, _recorder, _context = build(device=0)

    cameras.change(width=1920, height=1080)

    assert state.take_project_changed(), "nothing will save it"
    assert state.to_json()["camera"]["width"] == 1920


# ----------------------------------------------------------- a project loading


# ------------------------------------------------- the first picture, or not


def test_it_is_connecting_until_the_first_picture():
    """The open returning isn't enough: Disconnect appeared before the feed."""
    cameras, state, _pipeline, _recorder, context = build(device=0)

    cameras.connect()
    settle(context)
    assert state.camera_opening is True

    cameras.saw_a_picture()

    assert state.camera_opening is False
    assert state.camera_up()


def test_no_picture_in_time_gives_up_says_so_and_closes_it():
    from marimapper.ui.cameras import OPEN_TIMEOUT_SECONDS

    cameras, state, pipeline, recorder, context = build(device=0)
    cameras.connect()
    settle(context)

    cameras.check_opening(time.time() + OPEN_TIMEOUT_SECONDS + 1)
    settle(context)

    assert (state.camera_connected, state.camera_opening) == (False, False)
    assert "didn't send a picture within 30 seconds" in recorder.notices[0][0]
    assert pipeline.live_device() is None


def test_a_slow_camera_is_given_half_a_minute():
    """15 seconds gave up on cameras that were only slow to start."""
    cameras, state, _pipeline, recorder, context = build(device=0)
    cameras.connect()
    settle(context)

    cameras.check_opening(time.time() + 20)

    assert state.camera_opening is True
    assert recorder.notices == []


def test_an_open_that_returns_after_giving_up_is_closed_again():
    """A webcam's open can't be interrupted, only let go of when it returns."""
    import threading

    from marimapper.ui.cameras import OPEN_TIMEOUT_SECONDS

    cameras, state, pipeline, _recorder, context = build(device=0)
    pipeline.gate = threading.Event()
    cameras.connect()  # stuck opening

    cameras.check_opening(time.time() + OPEN_TIMEOUT_SECONDS + 1)
    assert state.camera_connected is False

    pipeline.gate.set()
    settle(context)  # the open returns, unwanted now
    settle(context)  # and is closed

    assert pipeline.live_device() is None


def test_a_loaded_project_s_camera_waits_for_connect():
    """Webcam numbers shift between sessions: someone who can see presses Connect."""
    cameras, state, pipeline, _recorder, _context = build(device=0, connected=True)

    cameras.take_saved()
    cameras.refresh()

    assert state.camera_connected is False
    assert (state.camera.source, state.camera.device) == (WEBCAM, 0)
    assert pipeline.opened == []
