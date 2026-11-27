import time
import threading

from marimapper.backends.fcmega.fcmega import FCMega
from functools import partial
import json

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

    def set_led(self, led_index: int, on: bool):
        self.leds[led_index] = (100, 100, 100) if on else (0, 0, 0)

    def close(self):
        self.running = False
        self.update_thread.join(timeout=STOP_SECONDS)
        self.fc_mega.close()

    def blackout(self, last_lit) -> None:
        self.leds = [(0, 0, 0) for _ in range(self.get_led_count())]

    def upload_map(self, positions: dict) -> None:
        print(f"Dummy upload of map: {len(positions)}")

    @staticmethod
    def download_map(positions: dict, led_count: int) -> tuple:
        print(f"Dummy download of map: {len(positions)}")

        return "bench_map.json", json.dumps(positions, indent=1).encode()

    def _run(self):
        while self.running:
            self.fc_mega.set_pixels(self.leds)
            self.fc_mega.update()
            time.sleep(0.02)
