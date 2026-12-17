"""A whole sweep with nothing stubbed but the hardware.

A real BackendLoop lights LEDs on a pretend strip, and a real CameraLoop
drives the scan through a pretend camera that draws a bright dot wherever
the lit LED is. Everything in between -- asking the backend thread and
waiting for it, looking with a timeout, waiting for darkness, the movement
check, find_led itself -- is the code a scan runs.
"""

import threading
import time

import numpy as np
import pytest

from marimapper.workers.backend_loop import BackendLoop
from marimapper.workers.camera_loop import CameraLoop
from marimapper.events import (
    Detected,
    PipelineStopped,
    ScanFailed,
    ScanFinished,
)
from marimapper.workers.camera_loop import FrameQueue

SIZE = 64  # square, so u and v are both pixels / SIZE
PATIENCE = 20.0
DONE = ScanFinished(3, kept=True)


class World:
    """Where each LED is in the frame, and which one is lit."""

    def __init__(self, positions: dict, dead=()):
        self.positions = dict(positions)
        self.dead = set(dead)  # wired up, but never lights
        self.lit = None
        self.stuck = set()  # told to go out, but still lit
        self.shift = (0.0, 0.0)
        self.glare = None  # something bright that is not an LED at all
        self.lock = threading.Lock()

    def frame(self) -> np.ndarray:
        image = np.zeros((SIZE, SIZE, 3), dtype=np.uint8)
        with self.lock:
            showing = ({self.lit} | self.stuck) - {None} - self.dead
            shift = self.shift
        if self.glare is not None:
            x, y = (int(c * SIZE) for c in self.glare)
            image[y - 1 : y + 2, x - 1 : x + 2] = 255
        for led_id in showing:
            u, v = self.positions[led_id]
            x = int((u + shift[0]) * SIZE)
            y = int((v + shift[1]) * SIZE)
            image[y - 1 : y + 2, x - 1 : x + 2] = 255
        return image


class Strip:
    """An LED driver that lights the world, one LED at a time."""

    def __init__(
        self, world: World, count: int, move_after=None, when_lit=None, lose_off=()
    ):
        self.world = world
        self.count = count
        # the camera is knocked once this LED has been lit
        self.move_after = move_after
        # led_id -> something that happens as it lights: a stop, a hang
        self.when_lit = dict(when_lit or {})
        # LEDs whose first "off" is lost on its way, so they stay lit
        self.lose_off = set(lose_off)

    def set_led(self, led_id, on):
        if on and led_id in self.when_lit:
            self.when_lit.pop(led_id)()
        with self.world.lock:
            if on:
                self.world.lit = led_id
                if led_id == self.move_after:
                    self.move_after = None
                    self.world.shift = (0.2, 0.0)
            elif led_id in self.lose_off:
                self.lose_off.discard(led_id)
                self.world.stuck.add(led_id)
            else:
                self.world.stuck.discard(led_id)
                if self.world.lit == led_id:
                    self.world.lit = None


class Camera:
    """Reads frames of the world; every exposure setting just works."""

    def __init__(self, world: World):
        self.world = world
        self.device = self  # what the camera loop releases when it lets go

    def release(self):
        pass

    def read(self):
        return self.world.frame()

    def reset(self):
        pass

    def set_autofocus(self, mode, focus=0):
        return True

    def set_exposure_mode(self, mode):
        return True

    def set_gain(self, gain):
        return True

    def set_exposure_ms(self, exposure):
        return True

    def eat(self, count=30):
        pass


class Said:
    def __init__(self):
        self.said = []
        self.lock = threading.Lock()

    def put(self, event):
        with self.lock:
            self.said.append(event)

    def finished(self) -> bool:
        with self.lock:
            return any(isinstance(event, ScanFinished) for event in self.said)

    def all(self) -> list:
        with self.lock:
            return list(self.said)


def sweep(world: World, led_ids: list, check_movement=False, move_after=None):
    """Run one scan end to end, and return everything the camera said."""
    return sweep_until(world, led_ids, None, check_movement, move_after)


def sweep_until(
    world,
    led_ids,
    also_stop_at,
    check_movement=False,
    move_after=None,
    when_lit=None,
    afterwards=None,
    lose_off=(),
    ignore_steady_lights=False,
):
    """As sweep, but done at also_stop_at too: a scan that fails says so
    instead of finishing. when_lit is handed the camera loop and returns
    {led_id: what happens as it lights}; afterwards runs before the threads
    are joined, to let go of anything a test left stuck. lose_off: LEDs
    whose first "off" never arrives."""
    camera = CameraLoop(
        Camera(world),
        dark_exposure=4.0,
        threshold=128,
        frame_queue=FrameQueue(),
        ignore_steady_lights=ignore_steady_lights,
    )
    strip = Strip(
        world,
        len(world.positions),
        move_after,
        when_lit(camera) if when_lit else None,
        lose_off,
    )
    backend = BackendLoop(strip)
    said = Said()
    camera.add_output_queue(said)
    backend.start()
    camera.start()
    try:
        # as Pipeline.start_scan does: the camera drives, asking the backend
        camera.scan(led_ids, view_id=3, check_movement=check_movement, backend=backend)

        deadline = time.time() + PATIENCE

        def over():
            return said.finished() or any(
                also_stop_at is not None and isinstance(event, also_stop_at)
                for event in said.all()
            )

        while not over() and time.time() < deadline:
            time.sleep(0.01)
        assert over(), f"the scan never finished: {said.all()}"
        return said.all()
    finally:
        if afterwards:
            afterwards()
        camera.stop()
        backend.stop()
        camera.join(timeout=PATIENCE)
        backend.join(timeout=PATIENCE)


def found(said: list) -> dict:
    return {
        event.led_id: event.point
        for event in said
        if isinstance(event, Detected) and event.found
    }


POSITIONS = {0: (0.25, 0.5), 1: (0.5, 0.5), 2: (0.75, 0.25)}


def test_every_lit_led_is_found_where_it_is():
    said = sweep(World(POSITIONS), [0, 1, 2])

    seen = found(said)
    assert sorted(seen) == [0, 1, 2]
    for led_id, (u, v) in POSITIONS.items():
        assert seen[led_id] == pytest.approx((u, v), abs=2 / SIZE)
    assert said[-1] == DONE


def test_an_led_that_never_lights_is_given_up_on_and_the_rest_carry_on():
    """Looking times out, rather than waiting for it forever."""
    said = sweep(World(POSITIONS, dead={1}), [0, 1, 2])

    assert sorted(found(said)) == [0, 2]
    assert Detected(1, found=False) in said
    assert said[-1] == DONE


def test_a_camera_that_stayed_put_passes_the_movement_check():
    said = sweep(World(POSITIONS), [0, 1, 2], check_movement=True)

    assert said[-1] == DONE
    # the second look at the first LED is the check, not another detection
    assert sorted(found(said)) == [0, 1, 2]
    assert len([e for e in said if isinstance(e, Detected)]) == 3


def test_a_camera_knocked_during_the_sweep_is_caught_by_the_movement_check():
    """The first LED is looked at again at the end, and it is not where it was."""
    said = sweep(World(POSITIONS), [0, 1, 2], check_movement=True, move_after=2)

    moved = said[-1]
    assert moved.moved and moved.view_id == 3
    assert moved.moved_by > 0.01, "how far, of the picture's width"


def test_a_knock_that_loses_the_first_led_is_caught_too():
    """Knocked so far the LED it checks against is out of sight: that is the
    biggest move of all, not a camera that stayed put."""
    world = World(POSITIONS)
    gone_by_the_end = {2: lambda: world.dead.add(0)}

    said = sweep_until(
        world,
        [0, 1, 2],
        None,
        check_movement=True,
        when_lit=lambda _camera: gone_by_the_end,
    )

    assert said[-1].moved and said[-1].moved_by is None
    assert said[-1].needs_asking(), "kept without asking"


def test_a_lost_led_is_not_called_a_move_when_nobody_asked_for_the_check():
    world = World(POSITIONS)
    gone_by_the_end = {2: lambda: world.dead.add(0)}

    said = sweep_until(world, [0, 1, 2], None, when_lit=lambda _camera: gone_by_the_end)

    assert said[-1] == DONE


def test_a_knock_is_caught_even_when_the_first_led_asked_for_is_hidden():
    """The first LED found is looked at again, not the first asked for:
    that one is out of sight here. Bench step G2."""
    said = sweep(
        World(POSITIONS, dead={0}), [0, 1, 2], check_movement=True, move_after=2
    )

    assert said[-1].moved
    assert said[-1].view_id == 3


def test_a_first_led_missed_at_the_start_is_not_taken_for_a_knock():
    """Seen at the end but not at the start, it used to be compared with a
    different LED, and a camera that never moved was said to. Bench step G3."""
    world = World(POSITIONS)
    # hidden as it first lights, in view again by the time the sweep ends
    hidden_once = {0: lambda: world.dead.add(0), 1: lambda: world.dead.discard(0)}

    said = sweep_until(
        world,
        [0, 1, 2],
        None,
        check_movement=True,
        when_lit=lambda _camera: hidden_once,
    )

    assert said[-1] == DONE


def test_a_sweep_that_finds_nothing_is_discarded():
    said = sweep(World(POSITIONS, dead={0, 1, 2}), [0, 1, 2])

    assert said[-1] == ScanFinished(3, kept=False)


def test_something_bright_before_the_scan_starts_stops_it_failing_loudly():
    """Checked once the strip is dark: a lit pixel then is not an LED."""
    world = World(POSITIONS)
    world.glare = (0.1, 0.9)

    said = sweep_until(world, [0, 1, 2], ScanFailed)

    assert ScanFailed() in said


def test_a_steady_light_is_ignored_when_asked_and_every_led_found_where_it_is():
    """A window or a lamp in view: only light new since each LED was lit counts."""
    world = World(POSITIONS)
    world.glare = (0.1, 0.9)

    said = sweep_until(world, [0, 1, 2], ScanFailed, ignore_steady_lights=True)

    seen = found(said)
    assert sorted(seen) == [0, 1, 2]
    for led_id, (u, v) in POSITIONS.items():
        assert seen[led_id] == pytest.approx((u, v), abs=2 / SIZE)
    assert said[-1] == DONE


def test_ignoring_steady_lights_still_finds_an_led_that_will_not_go_out(monkeypatch):
    """The picture is taken before each LED lights, so one that stays lit is
    new light, and still stops the scan rather than being recorded again."""
    from marimapper.workers import camera_loop

    monkeypatch.setattr(camera_loop, "DARKNESS_TIMEOUT_SECONDS", 0.2)
    world = World(POSITIONS)
    stays = {1: lambda: setattr(world, "glare", POSITIONS[1])}

    said = sweep_until(
        world,
        [0, 1, 2],
        ScanFailed,
        when_lit=lambda _c: stays,
        ignore_steady_lights=True,
    )

    assert sorted(found(said)) == [0]
    assert isinstance(said[-1], ScanFailed)


def test_an_led_that_stays_lit_is_given_up_on_rather_than_waited_for(monkeypatch):
    """Turned off but still there -- a stuck pixel -- is warned about, once."""
    from marimapper.workers import camera_loop

    monkeypatch.setattr(camera_loop, "DARKNESS_TIMEOUT_SECONDS", 0.2)
    world = World(POSITIONS)
    world.lit = 1
    loop = CameraLoop(Camera(world), dark_exposure=4.0, threshold=128, frame_queue=None)

    started = time.time()
    assert loop.wait_for_darkness(Camera(world), None) is False
    assert time.time() - started < 2


def test_an_led_still_lit_is_put_out_again_before_the_next_is_looked_for(
    monkeypatch,
):
    """LED 1's "off" is lost once. LED 2 never lights: anything seen while
    looking for it would be LED 1, still on. Bench step X10."""
    from marimapper.workers import camera_loop

    monkeypatch.setattr(camera_loop, "DARKNESS_TIMEOUT_SECONDS", 0.3)

    said = sweep_until(World(POSITIONS, dead={2}), [0, 1, 2], None, lose_off={1})

    assert sorted(found(said)) == [0, 1], "LED 2 was found where LED 1 was"
    assert Detected(2, found=False) in said


def test_an_led_that_will_not_go_out_stops_the_scan_saying_which(monkeypatch):
    """Asked again and again, and still there: better a stopped scan than every
    LED after it recorded in its place."""
    from marimapper.workers import camera_loop

    monkeypatch.setattr(camera_loop, "DARKNESS_TIMEOUT_SECONDS", 0.2)
    world = World(POSITIONS)
    # something bright appears where LED 1 is, and stays
    stays = {1: lambda: setattr(world, "glare", POSITIONS[1])}

    said = sweep_until(world, [0, 1, 2], ScanFailed, when_lit=lambda _c: stays)

    assert sorted(found(said)) == [0]
    assert isinstance(said[-1], ScanFailed)
    assert said[-1].message.startswith(
        "LED 1 was still lit after being turned off 3 times"
    )


def test_an_led_that_goes_out_is_seen_to_go_out():
    loop = CameraLoop(
        Camera(World(POSITIONS)),
        dark_exposure=4.0,
        threshold=128,
        frame_queue=None,
    )

    assert loop.wait_for_darkness(Camera(World(POSITIONS)), None) is True


# ------------------------------------- stopping, and a backend gone quiet


def test_stop_ends_the_scan_after_the_led_in_hand_keeping_what_it_found():
    said = sweep_until(
        World(POSITIONS),
        [0, 1, 2],
        None,
        when_lit=lambda camera: {1: camera.stop_scan},
    )

    assert sorted(found(said)) == [0, 1], "it carried on past the stop"
    assert said[-1] == ScanFinished(3, kept=True, stopped=True)


def test_a_backend_that_stops_answering_ends_the_scan_rather_than_hanging_it(
    monkeypatch,
):
    """A controller gone quiet mid-scan: said once the call times out."""
    import threading

    from marimapper.workers import backend_loop

    monkeypatch.setattr(backend_loop, "CALL_TIMEOUT_SECONDS", 0.3)
    stuck = threading.Event()

    started = time.time()
    said = sweep_until(
        World(POSITIONS),
        [0, 1, 2],
        PipelineStopped,
        when_lit=lambda _camera: {1: lambda: stuck.wait(PATIENCE)},
        afterwards=stuck.set,
    )

    assert time.time() - started < 5, "it sat out more than the timeout"
    assert sorted(found(said)) == [0]
    assert isinstance(said[-1], PipelineStopped)
    assert "0.3s" in said[-1].message


def test_a_driver_that_fails_mid_scan_ends_it_with_the_driver_s_reason():
    def refuses():
        raise OSError("the controller hung up")

    said = sweep_until(
        World(POSITIONS),
        [0, 1, 2],
        PipelineStopped,
        when_lit=lambda _camera: {2: refuses},
    )

    assert sorted(found(said)) == [0, 1]
    assert said[-1] == PipelineStopped(
        "The LED backend stopped answering mid-scan: the controller hung up."
    )


def test_a_long_sweep_on_a_camera_that_answers_at_once_finds_every_led():
    """The timeout learns from how fast LEDs show up. On a camera this quick
    it used to learn one shorter than a single look, and every LED after the
    tenth was missed."""
    count = 40
    positions = {
        i: (0.1 + 0.8 * (i % 8) / 7, 0.1 + 0.8 * (i // 8) / 4) for i in range(count)
    }

    said = sweep(World(positions), list(range(count)))

    assert sorted(found(said)) == list(range(count))
    assert said[-1] == DONE
