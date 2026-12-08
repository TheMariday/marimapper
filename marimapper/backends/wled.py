import re

import requests

# a controller that has gone quiet is said to have, rather than waited on for
# good: (connecting, reading) in seconds
TIMEOUT = (3.0, 5.0)

# an IP address or a dotted host name such as wled.local, with a port if it
# has one. A bare word is far more often a typo than a host on the network.
ADDRESS = re.compile(r"^([A-Za-z0-9\-]+\.)+[A-Za-z0-9\-]+(:\d{1,5})?$")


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
    # saved in projects: never rename it
    name = "WLED"
    settings = [
        ("server", "Server", "4.3.2.1", "The WLED controller's IP address."),
    ]

    def __init__(self, server):
        url = base_url(server)
        self.state_endpoint = f"{url}/json/state"
        self.info_endpoint = f"{url}/json/info"
        # one connection kept open, rather than a new one for every LED
        self.session = requests.Session()
        self.lit = None  # the one LED lit; reset_wled() starts it all dark
        try:
            self.led_count = self.read_led_count()
            self.reset_wled()
        except Exception:
            self.session.close()
            raise

    def read_led_count(self) -> int:
        """How long the strip is, for clearing all of it in one request."""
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

    def light(self, led_id: int | None) -> None:
        """One request either way: the LED lit before out, this one lit."""
        if led_id is None and self.lit is None:
            # all of them, as nothing says what else might be showing
            changes = [0, self.led_count, "000000"]
        else:
            changes = []
            if self.lit is not None and self.lit != led_id:
                changes += [self.lit, "000000"]
            if led_id is not None:
                changes += [led_id, "FFFFFF"]
        if changes:
            self.post({"seg": {"i": changes}}, "set LED state")
        self.lit = led_id

    def close(self):
        """Put the connection down; asked for by the loop when it stops."""
        self.session.close()
