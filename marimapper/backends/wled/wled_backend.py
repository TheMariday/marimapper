import re
from functools import partial

import requests

# a controller that has gone quiet is said to have, rather than waited on for
# good: (connecting, reading) in seconds
TIMEOUT = (3.0, 5.0)

# an IP address or a dotted host name such as wled.local, with a port if it
# has one. A bare word is far more often a typo than a host on the network.
ADDRESS = re.compile(r"^([A-Za-z0-9\-]+\.)+[A-Za-z0-9\-]+(:\d{1,5})?$")


def factory(server):
    return partial(Backend, server)


def base_url(address: str) -> str:
    """http://address, refusing anything that is not an address."""
    address = str(address).strip()
    if address.lower().startswith("http://"):
        address = address[len("http://") :]
    address = address.rstrip("/")
    if not (ADDRESS.match(address) or address.split(":")[0] == "localhost"):
        raise RuntimeError(
            f"WLED backend failed to start as {address!r} is not an IP address "
            "or a host name like wled.local"
        )
    return f"http://{address}"


class Backend:
    def __init__(self, wled_base_url):
        url = base_url(wled_base_url)
        self.state_endpoint = f"{url}/json/state"
        self.info_endpoint = f"{url}/json/info"
        # one connection kept open, rather than a new one for every LED
        self.session = requests.Session()
        try:
            self.led_count = self.get_led_count()
            self.reset_wled()
        except Exception:
            self.session.close()
            raise

    def get_led_count(self):
        response = self.session.get(self.info_endpoint, timeout=TIMEOUT)

        if response.status_code != 200:
            raise ConnectionError(
                f"Failed to retrieve LED count. Status code: {response.status_code}"
            )

        return response.json()["leds"]["count"]

    def post(self, payload: dict, doing: str) -> None:
        response = self.session.post(self.state_endpoint, json=payload, timeout=TIMEOUT)
        if response.status_code != 200:
            raise ConnectionError(
                f"WLED Backend failed to {doing}. Status code: {response.status_code}"
            )

    def reset_wled(self):
        """Every LED black, in one request rather than one per LED.

        LED numbers are counted from the start of segment 0, so it is made to
        span the whole strip and segment 1, which would overlap it, is removed:
        WLED's live state only, which its next boot preset puts back.
        """
        self.post(
            {
                "on": True,
                "seg": [
                    {
                        "id": 0,
                        "start": 0,
                        "stop": self.led_count,
                        "sel": True,
                        "fx": 0,
                        "i": [0, self.led_count, "000000"],
                    },
                    {"id": 1, "stop": 0},
                ],
            },
            "turn the LEDs off",
        )

    def blackout(self, last_lit) -> None:
        """All of them out at once, whatever was lit: one request either way."""
        self.post({"seg": {"i": [0, self.led_count, "000000"]}}, "turn the LEDs off")

    def set_led(self, led_index: int, on: bool):
        payload = {"seg": {"i": [led_index, "FFFFFF" if on else "000000"]}}
        self.post(payload, "set LED state")

    def close(self):
        """Put the connection down; asked for by the loop when it stops."""
        self.session.close()
