import time
import threading

from marimapper.backends.fcmega.fcmega import FCMega
from functools import partial

# Long enough for a write and a read of the reply to finish; the loop sleeps
# 0.02 between passes.
STOP_SECONDS = 2.0


def factory():
    return partial(Backend)


class Backend:

    def __init__(self):
        self.fc_mega = FCMega()
        self.leds = [(0, 0, 0) for _ in range(self.get_led_count())]
        self.running = True
        self.update_thread = threading.Thread(target=self._run, daemon=True)
        self.update_thread.start()

    def get_led_count(self):
        return 24 * 400

    def _run(self):
        while self.running:
            self.fc_mega.set_pixels(self.leds)
            self.fc_mega.update()
            time.sleep(0.02)

    def set_led(self, led_index: int, on: bool):

        self.leds[led_index] = (100, 100, 100) if on else (0, 0, 0)

    def close(self):
        """Stop writing to the serial port.

        The update thread is a daemon, so without this it outlives whoever
        made it and keeps writing to a port that may have gone -- which is
        a crash in somebody else's stack frame, not a tidy error here.
        """
        self.running = False
        self.update_thread.join(timeout=STOP_SECONDS)
        # the thread first: closing the port under it is a write to a handle
        # that has gone, which is the thing this is here to avoid
        self.fc_mega.close()
