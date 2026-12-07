"""Owns the LED driver, the one thread that touches it.

Everything reaches it as work on one queue, done in order: call() waits for
the result, submit() does not. Between jobs it blinks the LED under test.

Every LED change is one light(led_id): that LED lit and every other one out,
or with None, all of them out. A driver with only set_led(led_index, on), as
every V3 one has, is driven through SetLed, which does that one LED at a time.
"""

import logging
import time
from concurrent.futures import Future
from concurrent.futures import TimeoutError as NoAnswer
from queue import Empty, Queue
from threading import Event, Thread

FLASH_SECONDS = 0.4
# a controller gone quiet mid-scan ends the scan after this long
CALL_TIMEOUT_SECONDS = 5.0
UPLOAD_TIMEOUT_SECONDS = 30.0
# how long to wait for work before seeing to the blinking LED
IDLE_SECONDS = 1 / 60
# after the LEDs go out at the end, for the controller to apply it before it is closed
BLACKOUT_GRACE_SECONDS = 1.0


class BackendGone(RuntimeError):
    """The backend did not do what it was asked: it hung, failed, or stopped."""


logger = logging.getLogger(__name__)


def offers(backend, method: str) -> bool:
    """Whether the driver has this optional method. Asked by name, never by
    catching AttributeError: that would also swallow one raised inside it."""
    return callable(getattr(backend, method, None))


class SetLed:
    """light(), for a driver that only has set_led(led_index, on).

    It remembers the last LED it lit, the only one that can be on: going dark
    puts that one out, every time it's asked, as an "off" can be lost on its
    way and asked for again. What was showing before its first call isn't
    known, so that is left as it was. Everything else, close() and
    upload_map() say, is the driver's own.
    """

    def __init__(self, driver):
        self.driver = driver
        self.last = None  # the last LED lit, whether or not it's out now
        self.lit = None  # the LED lit now, as far as anything here knows

    def light(self, led_id: int | None) -> None:
        if led_id is None:
            if self.last is not None:
                self.driver.set_led(self.last, False)
            self.lit = None
            return
        if self.lit is not None and self.lit != led_id:
            self.driver.set_led(self.lit, False)
        self.driver.set_led(led_id, True)
        self.last = self.lit = led_id

    def __getattr__(self, name):
        return getattr(self.driver, name)


def lightable(driver):
    """The driver, with a light(led_id) whether it has one or only set_led."""
    return driver if offers(driver, "light") else SetLed(driver)


def backend_close(backend) -> bool:
    """Let a driver release a port or thread it holds, if it has close().
    True if it had one. Whatever close() raises is raised."""
    if not offers(backend, "close"):
        return False
    backend.close()
    return True


class BackendLoop(Thread):
    def __init__(self, led_backend):
        super().__init__()
        self._backend = lightable(led_backend)

        # (fn, future): everything asked of the driver
        self._calls: Queue = Queue()
        self._exit_event = Event()
        self._flashing = None  # the LED being blinked, while idle
        self._lit = False
        # whether anything here has driven the LEDs yet; until then the
        # controller's own show is left running, even through Disconnect
        self._touched = False
        # whether the last blink failed, so a dead link is logged once
        self._blink_failing = False
        self.daemon = True

    def call(self, fn, timeout: float = None):
        """Run fn(driver) on this thread and wait for its result.

        Raises BackendGone if the thread has stopped, the driver raised, or the
        timeout passed.
        """
        timeout = CALL_TIMEOUT_SECONDS if timeout is None else timeout
        if self._exit_event.is_set() or not self.is_alive():
            raise BackendGone("it has stopped")

        future = self.submit(fn)
        try:
            return future.result(timeout=timeout)
        except NoAnswer:
            raise BackendGone(f"no answer within {timeout:g}s") from None
        except BackendGone:
            raise
        except Exception as failure:  # the driver's own reason
            raise BackendGone(str(failure) or type(failure).__name__) from failure

    def submit(self, fn) -> Future:
        future: Future = Future()
        self._calls.put((fn, future))
        return future

    def go_dark(self) -> None:
        self.call(self._go_dark)

    def light(self, led_id: int) -> None:
        self.call(lambda driver: self._light(driver, led_id))

    def put_out(self, led_id: int) -> None:
        """led_id out: the only one that can be lit, so all of them."""
        self.call(lambda driver: self._light(driver, None))

    def set_test_led(self, led_id: int, on: bool) -> None:
        """Blink one LED while idle: a blink tells an LED from a reflection."""
        self.submit(lambda driver: self._blink(driver, led_id, on))

    def offers(self, method: str) -> bool:
        return offers(self._backend, method)

    def upload_map(self, positions: dict) -> None:
        """Send a map and wait for the controller to take it. From a job, not the loop."""
        self.call(
            lambda driver: driver.upload_map(positions),
            timeout=UPLOAD_TIMEOUT_SECONDS,
        )

    def stop(self) -> None:
        self._exit_event.set()

    def run(self):
        led_backend = self._backend

        while not self._exit_event.is_set():
            self.serve(led_backend, IDLE_SECONDS)
            self.blink(led_backend)

        # anyone still waiting is told now, not after a timeout
        self.refuse_waiting()

        if self._touched:
            logger.info("backend closing, blacking out")
            try:
                self._light(led_backend, None)
                time.sleep(BLACKOUT_GRACE_SECONDS)
            except Exception as failure:  # going anyway: it still gets closed
                logger.warning("could not black out the LEDs: %s", failure)
        try:
            backend_close(led_backend)
        except Exception as failure:
            logger.warning("the LED driver failed to close: %s", failure)

    def blink(self, led_backend) -> None:
        """flash(), where a driver failing is said once and tried again, not
        the end of the thread: one dropped packet while Configure blinked an
        LED used to take the backend, and the camera with it, down."""
        try:
            self.flash(led_backend)
        except Exception as failure:
            if not self._blink_failing:
                logger.warning("the LED driver failed blinking an LED: %s", failure)
            self._blink_failing = True
        else:
            self._blink_failing = False

    def serve(self, led_backend, wait: float) -> None:
        """Do whatever has been asked, waiting up to `wait` for something."""
        try:
            fn, future = self._calls.get(timeout=wait)
        except Empty:
            return

        while True:
            if future.set_running_or_notify_cancel():
                try:
                    future.set_result(fn(led_backend))
                except Exception as failure:
                    # a caller waiting is told; this is for one that is not
                    logger.warning("the LED driver failed: %s", failure)
                    future.set_exception(failure)
            if self._exit_event.is_set():
                return  # whatever is left is refused on the way out
            try:
                fn, future = self._calls.get_nowait()
            except Empty:
                return

    def refuse_waiting(self) -> None:
        while True:
            try:
                _fn, future = self._calls.get_nowait()
            except Empty:
                return
            if future.set_running_or_notify_cancel():
                future.set_exception(BackendGone("it has stopped"))

    def _go_dark(self, led_backend) -> None:
        # a blinking LED would be in half the scan's frames
        self._flashing, self._lit = None, False
        self._light(led_backend, None)

    def _blink(self, led_backend, led_id: int, on: bool) -> None:
        if on:
            self._flashing, self._lit = led_id, False
            return
        if self._flashing is not None:
            self._light(led_backend, None)
        self._flashing, self._lit = None, False

    def _light(self, led_backend, led_id) -> None:
        """Every LED change comes through here: led_id lit, or None for none."""
        self._touched = True
        led_backend.light(led_id)

    def flash(self, led_backend) -> None:
        if self._flashing is None:
            return

        lit = int(time.time() / FLASH_SECONDS) % 2 == 0
        if lit != self._lit:
            self._light(led_backend, self._flashing if lit else None)
            self._lit = lit
