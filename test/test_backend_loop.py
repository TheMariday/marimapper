"""The backend thread: the one thing that touches the LED driver.

Idle, it blinks the LED under test. During a scan the camera thread asks it
to light and put out each LED, and waits for each answer. What matters is
that every one of those is done on this thread, in order, and that somebody
waiting is told -- promptly -- when the answer is never coming.
"""

import threading
import time

import pytest

from marimapper.workers.backend_loop import (
    FLASH_SECONDS,
    BackendGone,
    BackendLoop,
)

PATIENCE = 10.0


class Strip:
    """An LED driver that writes down what it was asked, and from where."""

    def __init__(self, count=4):
        self.count = count
        self.changes = []
        self.threads = set()

    def get_led_count(self):
        return self.count

    def set_led(self, led_id, on):
        self.threads.add(threading.get_ident())
        self.changes.append((led_id, on))


@pytest.fixture
def running():
    """A started backend over a fresh strip, put down afterwards."""
    loops = []

    def start(strip=None):
        loop = BackendLoop(strip or Strip())
        loop.start()
        loops.append(loop)
        return loop

    yield start
    for loop in loops:
        loop.stop()
        loop.join(timeout=PATIENCE)


def flashes(strip, led_id, within=3.0) -> bool:
    """Wait for the LED to go on and off again at least once."""
    deadline = time.time() + within
    while time.time() < deadline:
        seen = [on for led, on in strip.changes if led == led_id]
        if True in seen and False in seen[seen.index(True) :]:
            return True
        time.sleep(FLASH_SECONDS / 4)
    return False


# --------------------------------------------- the LED you are looking for


def test_the_test_led_blinks_rather_than_sitting_there(running):
    """In a dark frame, a steady dot and a reflection look alike."""
    strip = Strip()
    backend = running(strip)

    backend.set_test_led(2, True)

    assert flashes(strip, 2), "it never blinked"


def test_turning_it_off_leaves_it_off(running):
    strip = Strip()
    backend = running(strip)
    backend.set_test_led(2, True)
    assert flashes(strip, 2)

    backend.set_test_led(2, False)
    time.sleep(FLASH_SECONDS * 3)

    assert strip.changes[-1] == (2, False)


def test_a_scan_going_dark_stops_the_blinking(running):
    """Otherwise it is lit through half the frames of the scan."""
    strip = Strip()
    backend = running(strip)
    backend.set_test_led(3, True)
    assert flashes(strip, 3)

    backend.go_dark()
    boundary = len(strip.changes)
    time.sleep(FLASH_SECONDS * 3)

    assert (3, True) not in strip.changes[boundary:], "it was still blinking"


# --------------------------------------------- what a scan asks, and waits on


def test_a_scan_s_calls_are_done_on_the_backend_thread_in_order(running):
    """Asked from another thread, but the driver only ever sees this one."""
    strip = Strip()
    backend = running(strip)
    asked_from = []

    def camera():
        asked_from.append(threading.get_ident())
        for led_id in (0, 1, 2):
            backend.light(led_id)
            backend.put_out(led_id)

    scanning = threading.Thread(target=camera)
    scanning.start()
    scanning.join(timeout=PATIENCE)

    assert strip.changes == [
        (0, False),  # what was showing, cleared before the first LED
        (0, True),
        (0, False),
        (1, True),
        (1, False),
        (2, True),
        (2, False),
    ]
    assert strip.threads == {backend.ident}
    assert asked_from[0] not in strip.threads


def test_each_call_has_happened_by_the_time_it_returns(running):
    """The whole point: the LED is on before anyone looks for it."""
    strip = Strip()
    backend = running(strip)

    backend.light(1)

    assert strip.changes[-1] == (1, True)


def test_a_call_returns_what_the_driver_gave(running):
    backend = running(Strip(count=7))

    assert backend.call(lambda driver: driver.get_led_count()) == 7


def test_a_driver_that_raises_says_why(running):
    backend = running()

    def refuses(_driver):
        raise OSError("the controller hung up")

    with pytest.raises(BackendGone, match="the controller hung up"):
        backend.call(refuses)


class PastTheEnd(Strip):
    """A driver asked for an LED its strip hasn't got."""

    def set_led(self, led_id, on):
        if led_id >= self.count:
            raise IndexError(f"LED {led_id} is past the end")
        super().set_led(led_id, on)


class Broken(Strip):
    """A driver with a bug in it: a typo'd attribute, say."""

    def set_led(self, led_id, on):
        raise AttributeError("'Broken' object has no attribute 'sokcet'")


@pytest.mark.parametrize(
    "driver, why", [(PastTheEnd(), "past the end"), (Broken(), "sokcet")]
)
def test_a_driver_failing_to_light_an_led_ends_the_scan(running, driver, why):
    """These used to be swallowed: the LED never lit, and the scan recorded it
    as missed, which looks just like a camera that can't see it."""
    backend = running(driver)

    with pytest.raises(BackendGone, match=why):
        backend.light(9)


class BrokenBlackout(Strip):
    def blackout(self, last_lit):
        raise AttributeError("'BrokenBlackout' object has no attribute 'sokcet'")


def test_a_blackout_that_fails_says_so_rather_than_leaving_the_led_lit(running):
    backend = running(BrokenBlackout())

    with pytest.raises(BackendGone, match="sokcet"):
        backend.go_dark()


def test_a_driver_that_hangs_is_given_up_on_after_the_timeout(running):
    backend = running()
    stuck = threading.Event()
    try:
        started = time.time()
        with pytest.raises(BackendGone, match="no answer within 0.2s"):
            backend.call(lambda _driver: stuck.wait(PATIENCE), timeout=0.2)
        assert time.time() - started < 2
    finally:
        stuck.set()


# ------------------------------------------------- blackout, and going dark


class Controller(Strip):
    """A driver with blackout(): it can clear what it was showing itself."""

    def __init__(self, count=4):
        super().__init__(count)
        self.closed = False

    def blackout(self, last_lit):
        self.changes.append(("blackout", last_lit))

    def close(self):
        self.closed = True


def stopped(backend):
    backend.stop()
    backend.join(timeout=PATIENCE)


def test_every_off_goes_through_blackout_with_the_last_led_lit(running):
    controller = Controller()
    backend = running(controller)

    backend.light(2)
    backend.put_out(2)
    backend.go_dark()

    assert controller.changes == [
        ("blackout", None),  # nothing known about what it was showing
        (2, True),
        ("blackout", 2),
        ("blackout", 2),
    ]


def test_without_blackout_an_unknown_strip_puts_out_led_zero(running):
    strip = Strip()
    backend = running(strip)

    backend.go_dark()

    assert strip.changes == [(0, False)]


def test_connecting_and_disconnecting_leaves_the_show_alone():
    """A controller showing something keeps showing it until an LED is lit."""
    controller = Controller()
    backend = BackendLoop(controller)
    backend.start()

    stopped(backend)

    assert controller.changes == []
    assert controller.closed, "close() still lets go of the controller"


def test_disconnecting_after_lighting_puts_it_out(running):
    controller = Controller()
    backend = BackendLoop(controller)
    backend.start()
    backend.light(3)

    stopped(backend)

    assert controller.changes[-1] == ("blackout", 3)
    assert controller.closed


def test_a_stopped_backend_is_refused_at_once():
    backend = BackendLoop(Strip())
    backend.start()
    backend.stop()
    backend.join(timeout=PATIENCE)

    started = time.time()
    with pytest.raises(BackendGone, match="it has stopped"):
        backend.light(0)
    assert time.time() - started < 0.5, "it sat out the timeout instead"


def test_a_call_waiting_when_the_backend_stops_is_told_so_promptly(running):
    """Not left to sit out the five-second timeout."""
    strip = Strip()
    backend = running(strip)
    busy = threading.Event()
    stuck = threading.Event()
    told = []

    def occupy(_driver):
        busy.set()
        stuck.wait(PATIENCE)

    def waits():
        try:
            backend.light(0)
        except BackendGone as gone:
            told.append((str(gone), time.time()))

    first = threading.Thread(target=lambda: backend.call(occupy))
    first.start()
    assert busy.wait(PATIENCE)
    second = threading.Thread(target=waits)
    second.start()
    time.sleep(0.1)  # queued behind the first

    stopped_at = time.time()
    backend.stop()
    stuck.set()
    second.join(timeout=PATIENCE)
    first.join(timeout=PATIENCE)

    assert told and told[0][0] == "it has stopped"
    assert told[0][1] - stopped_at < 2
