"""Owns the LED driver, the one thread that touches it.

Everything reaches it as work on one queue, done in order: call() waits for
the result, submit() does not. Between jobs it blinks the LED under test.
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
# after the last blackout, for the controller to apply it before it is closed
BLACKOUT_GRACE_SECONDS = 1.0


class BackendGone(RuntimeError):
    """The backend did not do what it was asked: it hung, failed, or stopped."""


logger = logging.getLogger(__name__)


def offers(backend, method: str) -> bool:
    """Whether the driver has this optional method. Asked by name, never by
    catching AttributeError: that would also swallow one raised inside it."""
    return callable(getattr(backend, method, None))


def backend_off(backend, last_lit=None) -> None:
    """Put the LEDs out: blackout(last_lit) if the driver has it, else set_led.

    last_lit is the only LED that can be lit, or None when that isn't known,
    such as a controller's own show still running when it was connected.
    Whatever the driver raises is raised.
    """
    if offers(backend, "blackout"):
        backend.blackout(last_lit)
    else:
        backend.set_led(0 if last_lit is None else last_lit, False)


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
        self._backend = led_backend

        # (fn, future): everything asked of the driver
        self._calls: Queue = Queue()
        self._exit_event = Event()
        self._flashing = None  # the LED being blinked, while idle
        self._lit = False
        # the only LED that can be lit: it lights one at a time. None: unknown
        self._last = None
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
        self.call(lambda driver: self._on(driver, led_id))

    def put_out(self, led_id: int) -> None:
        self.call(lambda driver: self._off(driver, led_id))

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
                self._off(led_backend, self._last)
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
        self._off(led_backend, self._last)

    def _blink(self, led_backend, led_id: int, on: bool) -> None:
        if on:
            self._flashing, self._lit = led_id, False
            return
        if self._flashing is not None:
            self._off(led_backend, self._flashing)
        self._flashing, self._lit = None, False

    def _on(self, led_backend, led_id: int) -> None:
        if not self._touched:
            # the first LED lit since connecting: clear whatever was showing
            self._off(led_backend, None)
        led_backend.set_led(led_id, True)
        self._last = led_id

    def _off(self, led_backend, last_lit) -> None:
        """Every LED going out comes through here: one path, blackout or not."""
        self._touched = True
        backend_off(led_backend, last_lit)

    def flash(self, led_backend) -> None:
        if self._flashing is None:
            return

        lit = int(time.time() / FLASH_SECONDS) % 2 == 0
        if lit != self._lit:
            if lit:
                self._on(led_backend, self._flashing)
            else:
                self._off(led_backend, self._flashing)
            self._lit = lit
