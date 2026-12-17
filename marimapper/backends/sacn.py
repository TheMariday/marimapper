"""sACN, also called E1.31: DMX universes sent over a network.

Section numbers are those of the standard, ANSI E1.31-2018:
https://tsp.esta.org/tsp/documents/docs/ANSI_E1-31-2018.pdf
"""

import logging
import math
import socket
import time
from contextlib import suppress
from threading import Event, Lock, Thread
from uuid import uuid4

from marimapper.led import MAX_LED_ID

logger = logging.getLogger(__name__)

PORT = 5568
CHANNELS_PER_UNIVERSE = 512
# how many of them each LED has
LED_TYPES = {"RGB": 3, "RGBW": 4}
# 6.2.7: the rest are reserved
FIRST_UNIVERSE, LAST_UNIVERSE = 1, 63999
# 6.2.3
MAX_PRIORITY = 200

# how often the background thread looks for anything due
TURN_SECONDS = 1 / 40
# 6.6.1: no universe is sent faster than DMX could, 44 times a second. Timed with
# perf_counter(), as on Windows monotonic() only moves every 16 ms
FASTEST_SECONDS = 1 / 44
# 6.6.2: a change is sent, then this many times more, then only now and then:
# every 0.8 to 1 second. Nearer 0.8, as a turn can come late
REPEATS = 3
# apart enough that they seldom hold up the next change, with FASTEST_SECONDS
REPEAT_SECONDS = 1 / 20
KEEP_ALIVE_SECONDS = 0.85
# 6.2.6
GOODBYES = 3
# 4.3: how often, and on which universe, it says which ones it is sending
DISCOVERY_SECONDS = 10
DISCOVERY_UNIVERSE = 64214
# as many as one of those has room for
MAX_UNIVERSES = 512

# where these are in a data packet: table 4-1
SEQUENCE = 111
OPTIONS = 112
CHANNELS_START = 126
STREAM_TERMINATED = 0x40

SOURCE_NAME = b"Marimapper"


def counted(label: str, value, lowest: int, highest: int) -> int:
    try:
        count = int(value)
    except (TypeError, ValueError):
        raise RuntimeError(
            f"sACN backend failed to start as {label} is not a number"
        ) from None
    if not lowest <= count <= highest:
        raise RuntimeError(
            f"sACN backend failed to start as {label} is {count}, "
            f"which is outside {lowest} to {highest}"
        )
    return count


def find_address(server: str) -> str:
    """Its IP address, looked up once, or blank for multicast."""
    server = str(server).strip()
    if not server:
        return ""
    try:
        return socket.gethostbyname(server)
    except (OSError, UnicodeError):
        raise RuntimeError(
            f"sACN backend failed to start as Server is {server}, which is not "
            "an IP address or the name of anything on this network"
        ) from None


def multicast(universe: int) -> str:
    """9.3.1: every universe has an address of its own."""
    return f"239.255.{universe >> 8}.{universe & 0xFF}"


def layer(content: bytes) -> bytes:
    """One of the layers each packet is made of, with its length before it."""
    return (0x7000 | len(content) + 2).to_bytes(2) + content


def packet(root_vector: int, cid: bytes, framing: bytes) -> bytearray:
    """Section 5: what every kind of packet starts with."""
    preamble = b"\x00\x10\x00\x00ASC-E1.17\x00\x00\x00"
    return bytearray(preamble + layer(root_vector.to_bytes(4) + cid + framing))


def data_packet(cid: bytes, universe: int, priority: int) -> bytearray:
    """Table 4-1: a universe with every channel at 0."""
    start_code = b"\x00"
    dmp = layer(
        b"\x02\xa1\x00\x00\x00\x01"
        + (CHANNELS_PER_UNIVERSE + 1).to_bytes(2)
        + start_code
        + bytes(CHANNELS_PER_UNIVERSE)
    )
    framing = layer(
        (2).to_bytes(4)
        + SOURCE_NAME.ljust(64, b"\x00")
        + bytes([priority])
        + b"\x00\x00"  # not synchronized with any other universe
        + b"\x00"  # sequence number
        + b"\x00"  # options
        + universe.to_bytes(2)
        + dmp
    )
    return packet(4, cid, framing)


def discovery_packet(cid: bytes, universes: range) -> bytearray:
    """Table 4-3: the universes being sent."""
    listed = layer(
        (1).to_bytes(4)
        + b"\x00\x00"  # the first page, and the last
        + b"".join(universe.to_bytes(2) for universe in universes)
    )
    framing = layer(
        (2).to_bytes(4) + SOURCE_NAME.ljust(64, b"\x00") + bytes(4) + listed
    )
    return packet(8, cid, framing)


class Universe:
    """One universe's packet, and when it was last sent."""

    def __init__(self, packet: bytearray, address: str):
        self.packet = packet
        self.address = address
        self.sent = -math.inf
        self.repeats = REPEATS  # how many are left before it slows down

    def is_due(self) -> bool:
        wait = REPEAT_SECONDS if self.repeats else KEEP_ALIVE_SECONDS
        return time.perf_counter() >= self.sent + wait

    def send(self, sock: socket.socket) -> None:
        """Now, or as soon as it may be."""
        time.sleep(max(0.0, self.sent + FASTEST_SECONDS - time.perf_counter()))
        sock.sendto(self.packet, (self.address, PORT))
        self.sent = time.perf_counter()
        # 6.2.5: counted for each universe on its own
        self.packet[SEQUENCE] = (self.packet[SEQUENCE] + 1) % 256


class Backend:
    """Lights an LED by setting all of its channels to full.

    LEDs run on from each other across consecutive universes, and none is
    split across two. From the first light() until close(), a thread repeats
    each universe as often as the standard asks."""

    # saved in projects: never rename it
    name = "sACN"

    settings = [
        (
            "server",
            "Server",
            "",
            "Leave blank to send to every controller, by multicast. Or type your "
            "controller's IP address or host name.",
        ),
        (
            "led_type",
            "LED type",
            "RGB",
            "If one LED lights in the wrong color along with part of the next, "
            "try the other one.",
            tuple(LED_TYPES),
        ),
        (
            "fixture_count",
            "Total fixture count",
            160,
            "How many LEDs there are, across every universe. Too many is fine: it's "
            "for turning them all off first.",
        ),
        (
            "base_universe",
            "Base universe",
            1,
            "The universe the first LED is in. sACN counts from 1.",
        ),
        (
            "priority",
            "Priority",
            100,
            "0 to 200. Controllers follow the highest, so set it above any other "
            "software that's sending to them.",
        ),
    ]

    def __init__(
        self,
        server: str,
        led_type: str,
        fixture_count: int,
        base_universe: int,
        priority: int,
    ):
        self.fixture_count = counted(
            "Total fixture count", fixture_count, 1, MAX_LED_ID
        )
        base = counted("Base universe", base_universe, FIRST_UNIVERSE, LAST_UNIVERSE)
        priority = counted("Priority", priority, 0, MAX_PRIORITY)
        self.channels = LED_TYPES[led_type]
        self.per_universe = CHANNELS_PER_UNIVERSE // self.channels
        needed = -(-self.fixture_count // self.per_universe)  # rounded up
        if needed > MAX_UNIVERSES:
            raise RuntimeError(
                f"sACN backend failed to start as {self.fixture_count} fixtures need "
                f"{needed} universes, and it can send {MAX_UNIVERSES} at most"
            )
        universes = range(base, base + needed)
        if universes[-1] > LAST_UNIVERSE:
            raise RuntimeError(
                f"sACN backend failed to start as {self.fixture_count} fixtures from "
                f"universe {base} run to universe {universes[-1]}, past sACN's last, "
                f"{LAST_UNIVERSE}"
            )
        address = find_address(server)

        # new each time, so nothing it sent before is taken for part of this
        cid = uuid4().bytes
        self.discovery = discovery_packet(cid, universes)
        self.discovery_due = 0.0
        self.universes = [
            Universe(data_packet(cid, each, priority), address or multicast(each))
            for each in universes
        ]

        self.lit = None  # the fixture lit, if one is
        self.lock = Lock()  # for everything above, and the socket
        self.closing = Event()
        # not started until light(): until then another show is left running
        self.stream = Thread(target=self.keep_sending, daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # or macOS and Linux refuse to send to a broadcast address
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

    def take_turn(self) -> None:
        """Whatever is due. Holding the lock."""
        for universe in self.universes:
            if universe.is_due():
                universe.send(self.sock)
                universe.repeats = max(0, universe.repeats - 1)

        if time.perf_counter() >= self.discovery_due:
            self.discovery_due = time.perf_counter() + DISCOVERY_SECONDS
            # multicast even when the universes are not, as it's for whoever asks.
            # No LED needs it, and if the link is down the universes say so
            with suppress(OSError):
                self.sock.sendto(self.discovery, (multicast(DISCOVERY_UNIVERSE), PORT))

    def keep_sending(self) -> None:
        failing = False  # so a dead link is logged once
        while not self.closing.wait(TURN_SECONDS):
            try:
                with self.lock:
                    self.take_turn()
            except OSError as failure:
                if not failing:
                    logger.warning("could not send sACN: %s", failure)
                failing = True
            else:
                failing = False

    def say_goodbye(self) -> None:
        """6.2.6: so controllers let go at once, rather than 2.5 seconds on."""
        for universe in self.universes * GOODBYES:
            universe.packet[OPTIONS] |= STREAM_TERMINATED
            universe.send(self.sock)

    def close(self) -> None:
        self.closing.set()
        try:
            if self.stream.is_alive():
                self.stream.join()
                self.say_goodbye()
        finally:
            self.sock.close()

    def set_fixture(self, fixture: int, level: int) -> Universe:
        """Every channel of it at level. Returns the universe it's in."""
        index, position = divmod(fixture, self.per_universe)
        universe = self.universes[index]
        first = CHANNELS_START + position * self.channels
        universe.packet[first : first + self.channels] = [level] * self.channels
        return universe

    def light(self, led_id: int | None) -> None:
        if led_id is not None and not 0 <= led_id < self.fixture_count:
            raise IndexError(f"there is no fixture {led_id}")

        starting = self.stream.ident is None
        with self.lock:
            changed = []
            if self.lit is not None:
                changed.append(self.set_fixture(self.lit, 0))
            if led_id is not None:
                changed.append(self.set_fixture(led_id, 255))
            self.lit = led_id
            if starting:  # what controllers were showing isn't known
                changed += self.universes
            # each once, still in order: the LED that was lit goes out first
            changed = dict.fromkeys(changed)

            # before sending any: the thread soon retries one that fails
            for universe in changed:
                universe.repeats = REPEATS
            for universe in changed:
                universe.send(self.sock)

        if starting:
            self.stream.start()
