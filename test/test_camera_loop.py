"""The camera's idle exposure, which is what a preview actually shows.

A scan looks through a dark camera. Idle, the camera runs at whatever it
does by default, so a threshold tuned against the preview is tuned against
the wrong picture. Dark mode closes that gap, and the thing worth pinning
down is that a scan -- which sets dark on its way in and default on its way
out -- does not quietly take it away again.
"""

import threading
import time

import pytest

from marimapper.processes.camera_loop import CameraLoop
from marimapper.processes.queues import FrameQueue

PATIENCE = 5.0


class FakeCamera:
    """Records every exposure change, in order."""

    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()
        self.released = False
        self.device = self  # what the loop releases when it lets go

    def release(self):
        self.released = True

    # what detector.set_cam_dark and set_cam_default drive
    def reset(self):
        with self.lock:
            self.calls.append("default")

    def set_autofocus(self, mode, focus=0):
        return True

    def set_exposure_mode(self, mode):
        return True

    def set_gain(self, gain):
        return True

    def set_exposure(self, exposure):
        with self.lock:
            self.calls.append(("dark", exposure))
        return True

    def eat(self, count=30):
        pass

    def read(self):
        import numpy as np

        return np.zeros((16, 16, 3), dtype=np.uint8)

    def history(self):
        with self.lock:
            return list(self.calls)


def modes(camera):
    """Just the exposure changes, collapsed: 'default' or the dark value."""
    seen = []
    for call in camera.history():
        value = "default" if call == "default" else call[1]
        if not seen or seen[-1] != value:
            seen.append(value)
    return seen


@pytest.fixture
def loop():
    camera = FakeCamera()
    running = CameraLoop(
        camera, dark_exposure=-8, threshold=128, frame_queue=FrameQueue()
    )
    running.start()
    try:
        yield running, camera
    finally:
        running.stop()
        running.join(timeout=PATIENCE)


def wait_for(camera, predicate, timeout=PATIENCE):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate(modes(camera)):
            return True
        time.sleep(0.01)
    return False


def test_idle_runs_at_the_cameras_own_exposure(loop):
    _running, camera = loop

    assert wait_for(camera, lambda seen: seen == ["default"])


def test_asking_for_dark_takes_the_camera_down(loop):
    running, camera = loop
    assert wait_for(camera, lambda seen: seen == ["default"])

    running.set_dark(True)

    assert wait_for(camera, lambda seen: seen[-1] == -8)


def test_turning_it_off_puts_the_camera_back(loop):
    running, camera = loop
    running.set_dark(True)
    assert wait_for(camera, lambda seen: seen[-1] == -8)

    running.set_dark(False)

    assert wait_for(camera, lambda seen: seen[-1] == "default")


def test_the_exposure_slider_re_applies_while_dark(loop):
    """Otherwise dragging it does nothing until the next scan."""
    running, camera = loop
    running.set_dark(True)
    assert wait_for(camera, lambda seen: seen[-1] == -8)

    running.set_exposure(-3)

    assert wait_for(camera, lambda seen: seen[-1] == -3)


def test_the_exposure_slider_leaves_a_light_camera_alone(loop):
    """It is the scanning exposure; nothing should go dark on a drag."""
    running, camera = loop
    assert wait_for(camera, lambda seen: seen == ["default"])

    running.set_exposure(-3)
    time.sleep(0.2)

    assert modes(camera) == ["default"]


def test_dark_is_not_the_default(loop):
    """A camera opened to be looked through should look like the room."""
    _running, camera = loop
    time.sleep(0.2)

    assert modes(camera) == ["default"]


# ------------------------------------- a scan, which drives the exposure too


class Backend:
    """A backend thread that answers at once and writes down what it was asked.

    on_light runs as an LED is lit: a stop pressed, or the backend going.
    """

    def __init__(self, on_light=None):
        self.asked = []
        self.on_light = on_light or (lambda led_id: None)

    def go_dark(self):
        self.asked.append("dark")

    def light(self, led_id):
        self.asked.append(("on", led_id))
        self.on_light(led_id)

    def put_out(self, led_id):
        self.asked.append(("off", led_id))


@pytest.fixture
def scanning():
    camera = FakeCamera()
    running = CameraLoop(
        camera,
        dark_exposure=-8,
        threshold=128,
        frame_queue=FrameQueue(),
    )
    running.start()
    try:
        yield running, camera
    finally:
        running.stop()
        running.join(timeout=PATIENCE)


def test_a_scan_goes_dark_and_comes_back(scanning):
    running, camera = scanning
    assert wait_for(camera, lambda seen: seen == ["default"])

    running.scan([], view_id=0, backend=Backend())

    assert wait_for(camera, lambda seen: seen == ["default", -8, "default"])


def test_a_scan_does_not_take_dark_preview_away(scanning):
    """run_scan ends on set_cam_default, which would quietly undo the mode."""
    running, camera = scanning
    running.set_dark(True)
    assert wait_for(camera, lambda seen: seen[-1] == -8)

    running.scan([], view_id=0, backend=Backend())

    # back to dark of its own accord, rather than left at the camera's default
    assert wait_for(camera, lambda seen: seen[-1] == -8 and len(seen) >= 3)


def test_a_scan_from_a_light_camera_leaves_it_light(scanning):
    running, camera = scanning
    assert wait_for(camera, lambda seen: seen == ["default"])

    running.scan([], view_id=0, backend=Backend())
    assert wait_for(camera, lambda seen: len(seen) >= 3)
    time.sleep(0.2)

    assert modes(camera)[-1] == "default"


# --------------------------------------------- how a scan says it has ended


class Said:
    """An output queue that writes down what it was told."""

    def __init__(self):
        self.said = []

    def put(self, control, data):
        self.said.append((control, data))


def a_loop():
    loop = CameraLoop(
        FakeCamera(), dark_exposure=-8, threshold=128, frame_queue=FrameQueue()
    )
    said = Said()
    loop.add_output_queue(said)
    loop.wait_for_darkness = lambda *_: True
    return loop, said


def a_stopped_scan(finds_it: bool) -> list:
    from marimapper.led import Point2D

    loop, said = a_loop()
    loop.look = lambda *_: Point2D(0.5, 0.5) if finds_it else None
    # Stop pressed while the first LED is lit
    backend = Backend(on_light=lambda led_id: loop.stop_scan())

    loop.run_scan(loop._camera, None, None, [0, 1, 2], 7, False, backend)

    return [control for control, _ in said.said]


def test_a_stopped_scan_is_kept_with_what_it_found():
    from marimapper.processes.queues import DetectionControlEnum as Control

    assert a_stopped_scan(finds_it=True) == [Control.DETECT, Control.STOPPED]


def test_a_stopped_scan_that_found_nothing_is_still_discarded():
    from marimapper.processes.queues import DetectionControlEnum as Control

    assert a_stopped_scan(finds_it=False) == [Control.SKIP, Control.DELETE]


def test_a_scan_whose_camera_moved_is_kept_to_be_asked_about():
    """Not discarded out of hand: whoever is scanning decides."""
    from marimapper.led import Point2D
    from marimapper.processes.queues import DetectionControlEnum as Control

    loop, said = a_loop()
    # the first LED seen at one side of the frame, then the other
    seen = iter([Point2D(0.1, 0.1), Point2D(0.5, 0.5), Point2D(0.9, 0.9)])
    loop.look = lambda *_: next(seen)

    loop.run_scan(loop._camera, None, None, [0, 1], 7, True, Backend())

    assert [control for control, _ in said.said] == [
        Control.DETECT,
        Control.DETECT,
        Control.MOVED,
    ]


def a_scan_whose_first_led_moved(by: float, **tolerance) -> list:
    """Two LEDs found, then the first seen again, by along the picture."""
    from marimapper.led import Point2D

    loop, said = a_loop()
    seen = iter([Point2D(0.5, 0.5), Point2D(0.2, 0.2), Point2D(0.5 + by, 0.5)])
    loop.look = lambda *_: next(seen)

    loop.run_scan(loop._camera, None, None, [0, 1], 7, True, Backend(), **tolerance)

    return said.said


def test_a_moved_scan_says_how_far_its_first_led_went():
    from marimapper.processes.queues import DetectionControlEnum as Control

    control, moved = a_scan_whose_first_led_moved(by=0.015)[-1]

    assert control == Control.MOVED
    assert moved.view_id == 7
    assert moved.distance == pytest.approx(0.015)


def test_a_move_within_the_tolerance_given_is_not_one():
    from marimapper.processes.queues import DetectionControlEnum as Control

    said = a_scan_whose_first_led_moved(by=0.015, movement_tolerance=0.02)

    assert said[-1] == (Control.DONE, 7)


def test_each_led_is_lit_before_it_is_looked_for_and_out_before_the_next():
    """The order the whole scan depends on, now in one place."""
    from marimapper.led import Point2D

    loop, _said = a_loop()
    backend = Backend()
    loop.look = lambda *_: backend.asked.append("look") or Point2D(0.5, 0.5)

    loop.run_scan(loop._camera, None, None, [4, 5], 7, False, backend)

    assert backend.asked == [
        "dark",
        ("on", 4),
        "look",
        ("off", 4),
        ("on", 5),
        "look",
        ("off", 5),
        "dark",
    ]


def test_the_movement_check_lights_the_first_led_again_at_the_end():
    from marimapper.led import Point2D

    loop, _said = a_loop()
    backend = Backend()
    loop.look = lambda *_: Point2D(0.5, 0.5)

    loop.run_scan(loop._camera, None, None, [4, 5], 7, True, backend)

    lit = [step[1] for step in backend.asked if step != "dark" and step[0] == "on"]
    assert lit == [4, 5, 4]


def test_a_backend_gone_mid_scan_ends_it_saying_why():
    from marimapper.led import Point2D
    from marimapper.processes.backend_loop import BackendGone
    from marimapper.processes.queues import DetectionControlEnum as Control

    def goes(led_id):
        if led_id == 1:
            raise BackendGone("no answer within 5s")

    loop, said = a_loop()
    loop.look = lambda *_: Point2D(0.5, 0.5)
    backend = Backend(on_light=goes)

    loop.run_scan(loop._camera, None, None, [0, 1, 2], 7, False, backend)

    assert [control for control, _ in said.said] == [
        Control.DETECT,
        Control.UNANSWERED,
    ]
    assert said.said[-1][1] == "no answer within 5s"
    # and it does not ask a backend that has stopped answering to go dark
    assert backend.asked[-1] == ("on", 1)


def test_a_stray_led_fails_the_scan_before_anything_is_lit(monkeypatch):
    """A lit pixel with the strip dark is not an LED: say so, light nothing."""
    from marimapper.led import Point2D
    from marimapper.processes import camera_loop
    from marimapper.processes.queues import DetectionControlEnum as Control

    monkeypatch.setattr(camera_loop, "find_led", lambda *_: Point2D(0.5, 0.5))
    loop, said = a_loop()
    backend = Backend()

    loop.run_scan(loop._camera, None, None, [0, 1], 7, False, backend)

    assert said.said == [(Control.FAIL, None)]
    assert backend.asked == ["dark", "dark"], "it lit LEDs anyway"


# ------------------------------------------- what the preview marks, and when


@pytest.fixture
def looked(monkeypatch):
    """Every time the idle loop ran the detector over a frame."""
    from marimapper.processes import camera_loop

    calls = []

    def find_led(cam, threshold, display=None):
        calls.append(threshold)
        return None

    monkeypatch.setattr(camera_loop, "find_led", find_led)
    return calls


def test_a_light_preview_is_not_marked_up(loop, looked):
    """In a lit room everything is over the threshold; marking it says nothing."""
    running, camera = loop
    assert wait_for(camera, lambda seen: seen == ["default"])
    time.sleep(0.2)

    assert looked == []
    assert not running._frame_queue.empty(), "the plain picture was not sent"


def test_a_dark_preview_shows_what_the_threshold_picks_up(loop, looked):
    running, camera = loop
    running.set_dark(True)
    assert wait_for(camera, lambda seen: seen[-1] == -8)
    time.sleep(0.2)

    assert looked, "the dark preview was not run through the detector"


# ------------------------------------------- finding out what it can be told


class IgnoresExposure(FakeCamera):
    """A webcam whose driver turns down every exposure it is offered."""

    def set_exposure(self, exposure):
        return False


@pytest.mark.parametrize(
    "device, camera, controls",
    [
        (0, FakeCamera, True),
        (0, IgnoresExposure, False),
        # a stream that claims to have taken it is still a stream
        ("http://192.168.1.20:8080/video", FakeCamera, False),
    ],
)
def test_opening_finds_out_whether_exposure_can_be_set(
    monkeypatch, device, camera, controls
):
    from marimapper.processes import camera_loop

    monkeypatch.setattr(camera_loop, "Camera", lambda _device, *_capture: camera())

    opened = CameraLoop.open(
        device, dark_exposure=-8, threshold=128, frame_queue=FrameQueue()
    )

    assert opened.controls_exposure is controls


# ------------------------------------------------ a camera that stops answering


class Unplugged(FakeCamera):
    def read(self):
        raise Exception("Failed to read image")


def test_a_camera_that_stops_answering_says_so():
    from marimapper.processes.queues import DetectionControlEnum as Control

    loop = CameraLoop(
        Unplugged(),
        dark_exposure=-8,
        threshold=128,
        frame_queue=FrameQueue(),
    )
    said = Said()
    loop.add_output_queue(said)

    loop.start()
    loop.join(timeout=PATIENCE)

    assert not loop.is_alive()
    assert said.said == [(Control.LOST, "Failed to read image")]


def test_a_camera_that_stops_answering_is_still_let_go():
    """Released, so plugging it back in and pressing Connect can open it again."""
    camera = Unplugged()
    loop = CameraLoop(camera, dark_exposure=-8, threshold=128, frame_queue=FrameQueue())

    loop.start()
    loop.join(timeout=PATIENCE)

    assert camera.released


def test_stopping_puts_the_camera_back_and_lets_go(loop):
    running, camera = loop

    running.stop()
    running.join(timeout=PATIENCE)

    assert camera.history()[-1] == "default"
    assert camera.released


class RefusesDark(FakeCamera):
    def set_exposure(self, exposure):
        raise RuntimeError("the driver fell over")


def test_a_camera_that_fails_while_opening_is_let_go(monkeypatch):
    from marimapper.processes import camera_loop

    camera = RefusesDark()
    monkeypatch.setattr(camera_loop, "Camera", lambda *_args: camera)

    with pytest.raises(RuntimeError, match="fell over"):
        CameraLoop.open(0, dark_exposure=-8, threshold=128, frame_queue=FrameQueue())

    assert camera.released


def test_opening_asks_the_camera_for_its_size_and_format(monkeypatch):
    from marimapper.processes import camera_loop

    asked = []
    monkeypatch.setattr(
        camera_loop, "Camera", lambda *args: asked.append(args) or FakeCamera()
    )

    CameraLoop.open(
        0,
        dark_exposure=-8,
        threshold=128,
        frame_queue=FrameQueue(),
        resolution=(1920, 1080),
        fourcc="MJPG",
    )

    assert asked == [(0, (1920, 1080), "MJPG")]


def test_one_lost_mid_scan_still_puts_the_leds_out():
    """The camera going is no reason to leave an LED lit."""
    from marimapper.processes.queues import DetectionControlEnum as Control

    loop = CameraLoop(
        Unplugged(), dark_exposure=-8, threshold=128, frame_queue=FrameQueue()
    )
    said = Said()
    loop.add_output_queue(said)
    backend = Backend()
    loop.scan([0, 1], view_id=0, backend=backend)

    loop.start()
    loop.join(timeout=PATIENCE)

    assert backend.asked[-1] == "dark"
    assert said.said == [(Control.LOST, "Failed to read image")]


# ------------------------------------------------ a preview no bigger than shown


@pytest.mark.parametrize(
    "size, expected",
    [
        ((1080, 1920), (360, 640)),
        ((720, 1280), (360, 640)),
        ((480, 640), (480, 640)),
        ((240, 320), (240, 320)),
        ((1200, 1600), (480, 640)),
    ],
)
def test_a_preview_is_shrunk_to_fit_and_keeps_its_shape(size, expected):
    import numpy as np

    from marimapper.camera import shrunk
    from marimapper.processes.camera_loop import PREVIEW_MAX_SIZE

    frame = np.zeros((*size, 3), np.uint8)

    assert shrunk(frame, PREVIEW_MAX_SIZE).shape[:2] == expected


def test_a_stop_pressed_before_the_first_led_lights_nothing():
    """Bench step S8: Stop pressed straight after Start still lit the first LED."""
    from marimapper.processes.queues import DetectionControlEnum as Control

    loop, said = a_loop()
    backend = Backend()
    loop.stop_scan()

    loop.run_scan(loop._camera, None, None, [4, 5], 7, False, backend)

    assert not [step for step in backend.asked if step != "dark"], "an LED was lit"
    assert said.said == [(Control.DELETE, 7)]


def test_focus_and_gain_change_what_the_dark_picture_is_held_at():
    loop = CameraLoop(
        FakeCamera(), dark_exposure=-8, threshold=128, frame_queue=FrameQueue()
    )
    assert loop.dark_settings() == (-8, 0, 0), "as before: focus far, no gain"

    loop.set_focus(40)
    loop.set_gain(12)
    loop.read_settings()
    assert loop.dark_settings() == (-8, 40, 12)
    assert loop.wanted_exposure() is None, "not dark: the camera's own settings"

    loop.set_focus(None)
    loop.set_dark(True)
    loop.read_settings()
    assert loop.wanted_exposure() == (-8, None, 12)
