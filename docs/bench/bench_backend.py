"""A custom backend for the bench test: every extra method, every call said out loud.

    marimapper --custom-backend docs/bench/bench_backend.py

It lights the FCMega's LEDs through marimapper's own FCMega backend, and
prints each call it gets, so the Custom backend section can be checked from
the console. What it gets wrong on purpose are boxes under Backend: change
them and press Connect. They're greyed out while connected,
so a fault goes in or out with Disconnect and Connect, no restart.
"""

import json
from pathlib import Path

from marimapper.backends.fcmega.fcmega_backend import Backend as FCMega
from marimapper.ui.settings import Setting

UPLOADED = Path(__file__).with_name("bench_backend_uploaded.json")
NONE = -1  # no LED: the fault is off


def say(message: str) -> None:
    # flushed: the bench reads it while marimapper is still running
    print(f"[bench backend] {message}", flush=True)


class Backend:

    settings = (
        Setting(
            "skip_first_off",
            "Skip first off",
            NONE,
            "Ignore the first time this LED is put out. -1 for none.",
        ),
        Setting(
            "never_off",
            "Never off",
            NONE,
            "Ignore every time this LED is put out. -1 for none.",
        ),
        Setting(
            "fail_connect",
            "Fail connect with",
            "",
            "Raise this from __init__, so Connect fails with it. Empty for none.",
        ),
    )

    def __init__(
        self,
        skip_first_off=NONE,
        never_off=NONE,
        fail_connect="",
    ):
        say(
            f"__init__(skip_first_off={skip_first_off}, never_off={never_off}, "
            f"fail_connect={fail_connect!r})"
        )

        if fail_connect:
            raise RuntimeError(fail_connect)

        self.skip_first_off = None if skip_first_off == NONE else skip_first_off
        self.never_off = None if never_off == NONE else never_off

        self.inner = FCMega()
        say(f"driving the FCMega, which reports {self.get_led_count()} LEDs")

    def get_led_count(self) -> int:
        return self.inner.get_led_count()

    def ignores_off(self, led_index) -> bool:
        """Whether this time LED led_index is put out goes missing."""
        if led_index is None:
            return False
        if led_index == self.never_off:
            say(f"  ...and ignored it: LED {led_index} never goes out")
            return True
        if led_index == self.skip_first_off:
            self.skip_first_off = None  # only the once
            say(f"  ...and ignored it, this once: LED {led_index} stays lit")
            return True
        return False

    def set_led(self, led_index: int, on: bool) -> None:
        say(f"set_led({led_index}, {on})")
        if not on and self.ignores_off(led_index):
            return
        self.inner.set_led(led_index, on)

    def blackout(self, last_lit) -> None:
        say(f"blackout({last_lit})")
        if self.ignores_off(last_lit):
            return
        if last_lit is not None:
            self.inner.set_led(last_lit, False)
        else:
            # nobody knows what's lit: the lot
            for led in range(self.get_led_count()):
                self.inner.set_led(led, False)

    def close(self) -> None:
        say("close()")
        self.inner.close()

    def upload_map(self, positions: dict) -> None:
        say(f"upload_map, given {len(positions)} positions; saved to {UPLOADED.name}")
        UPLOADED.write_text(
            json.dumps({str(led): list(xyz) for led, xyz in positions.items()}),
            encoding="utf-8",
        )

    @staticmethod
    def download_map(positions: dict, led_count: int) -> tuple:
        say(f"download_map, given {len(positions)} positions and led_count {led_count}")
        body = {
            "led_count": led_count,
            "positions": {str(led): list(xyz) for led, xyz in positions.items()},
        }
        return "bench_map.json", json.dumps(body, indent=1).encode()
