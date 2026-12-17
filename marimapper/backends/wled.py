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


def addresses(server: str) -> list[str]:
    """The controllers in the Server box: one address, or several split by commas."""
    found = [a.strip() for a in str(server).split(",") if a.strip()]
    return found or [""]  # nothing at all is refused by base_url, with its message


class Controller:
    """One WLED controller and the LED numbers it drives: first .. first + led_count - 1."""

    def __init__(self, url: str, first: int):
        self.state_endpoint = f"{url}/json/state"
        self.info_endpoint = f"{url}/json/info"
        self.first = first
        self.led_count = 0


class Backend:
    # saved in projects: never rename it
    name = "WLED"
    settings = [
        (
            "server",
            "Server",
            "4.3.2.1",
            "The WLED controller's IP address. Several controllers, split by "
            "commas, are one strip: the LED numbers carry on from one to the next.",
        ),
    ]

    def __init__(self, server):
        urls = [base_url(address) for address in addresses(server)]
        # one session kept open, rather than a new connection for every LED
        self.session = requests.Session()
        self.lit = None  # the one LED lit; reset_wled() starts it all dark
        self.controllers = []
        try:
            first = 0
            for url in urls:
                controller = Controller(url, first)
                controller.led_count = self.read_led_count(controller)
                self.controllers.append(controller)
                first += controller.led_count
            self.led_count = first
            self.reset_wled()
        except Exception:
            self.session.close()
            raise

    def read_led_count(self, controller: Controller) -> int:
        """How long a controller's strip is, for clearing all of it in one request."""
        response = self.session.get(controller.info_endpoint, timeout=TIMEOUT)

        if response.status_code != 200:
            raise ConnectionError(
                f"Failed to retrieve LED count. Status code: {response.status_code}"
            )

        return response.json()["leds"]["count"]

    def post(self, controller: Controller, payload: dict, doing: str) -> None:
        response = self.session.post(
            controller.state_endpoint, json=payload, timeout=TIMEOUT
        )
        if response.status_code != 200:
            raise ConnectionError(
                f"WLED Backend failed to {doing}. Status code: {response.status_code}"
            )

    def reset_wled(self):
        """Every LED black, in one request per controller rather than one per LED.

        LED numbers are counted from the start of segment 0, so it is made to
        span the whole strip and segment 1, which would overlap it, is removed:
        WLED's live state only, which its next boot preset puts back.
        """
        for controller in self.controllers:
            self.post(
                controller,
                {
                    "on": True,
                    "seg": [
                        {
                            "id": 0,
                            "start": 0,
                            "stop": controller.led_count,
                            "sel": True,
                            "fx": 0,
                            "i": [0, controller.led_count, "000000"],
                        },
                        {"id": 1, "stop": 0},
                    ],
                },
                "turn the LEDs off",
            )

    def controller_of(self, led_id: int) -> Controller:
        """The controller that drives an LED: the last one starting at or before it."""
        found = self.controllers[0]
        for controller in self.controllers:
            if controller.first <= led_id:
                found = controller
        return found

    def light(self, led_id: int | None) -> None:
        """The LED lit before out, this one lit: one request on one controller,
        two when they are on different controllers."""
        if led_id is None and self.lit is None:
            # all of them, as nothing says what else might be showing
            for controller in self.controllers:
                changes = [0, controller.led_count, "000000"]
                self.post(controller, {"seg": {"i": changes}}, "set LED state")
            return
        changes = {}  # controller: its changes, in the order they are made
        if self.lit is not None and self.lit != led_id:
            off = self.controller_of(self.lit)
            changes.setdefault(off, []).extend([self.lit - off.first, "000000"])
        if led_id is not None:
            on = self.controller_of(led_id)
            changes.setdefault(on, []).extend([led_id - on.first, "FFFFFF"])
        for controller, its_changes in changes.items():
            self.post(controller, {"seg": {"i": its_changes}}, "set LED state")
        self.lit = led_id

    def close(self):
        """Put the connection down; asked for by the loop when it stops."""
        self.session.close()
