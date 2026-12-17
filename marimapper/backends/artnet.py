import logging
import socket
from threading import Event, Lock, Thread

from marimapper.led import MAX_LED_ID

logger = logging.getLogger(__name__)

PORT = 6454
# a universe's DMX channels; a fixture never straddles two
CHANNELS_PER_UNIVERSE = 512
# how many of them each LED has
LED_TYPES = {"RGB": 3, "RGBW": 4}
# Art-Net's port address is 15 bits: net, sub-net and universe together
FIRST_UNIVERSE, LAST_UNIVERSE = 0, 0x7FFF
# between rounds of every universe: up to 40 a second, under the 44 DMX can do
ROUND_SECONDS = 1 / 40
# where an ArtDMX packet's channels start, and its sequence number is
CHANNELS_START = 18
SEQUENCE = 12


def counted(label: str, value, lowest: int, highest: int) -> int:
    """One of the numbers the buffers are sized from, which has to be one."""
    try:
        count = int(value)
    except (TypeError, ValueError):
        raise RuntimeError(
            f"ArtNet backend failed to start as {label} is not a number"
        ) from None

    if not lowest <= count <= highest:
        raise RuntimeError(
            f"ArtNet backend failed to start as {label} is {count}, "
            f"which is outside {lowest} to {highest}"
        )

    return count


def find_address(server: str) -> str:
    """Its IP address, looked up once: a name would be again for every packet."""
    server = str(server).strip()
    if not server:
        raise RuntimeError("ArtNet backend failed to start as Server is blank")
    try:
        return socket.gethostbyname(server)
    except (OSError, UnicodeError):
        raise RuntimeError(
            f"ArtNet backend failed to start as Server is {server}, which is not "
            "an IP address or the name of anything on this network"
        ) from None


def dmx_packet(universe: int) -> bytearray:
    """An ArtDMX packet, with every channel at 0. The spec splits the universe
    into net, sub-net and universe, but together they are just the one number."""
    return bytearray(
        b"Art-Net\x00"
        + b"\x00\x50"  # ArtDMX
        + b"\x00\x0e"  # version 14
        + b"\x00"  # sequence number
        + b"\x00"  # physical port
        + universe.to_bytes(2, "little")
        + CHANNELS_PER_UNIVERSE.to_bytes(2)
        + bytes(CHANNELS_PER_UNIVERSE)
    )


# ArtSync: tells devices that wait for one to show every universe they were sent
SYNC_PACKET = b"Art-Net\x00" + b"\x00\x52" + b"\x00\x0e" + b"\x00\x00"


class Backend:
    """Backend for Art-Net devices.

    This backend assumes your fixtures are on consecutive Art-Net universes, with no gaps, and that
    they only have brightness channels. This should work with most common Art-Net LED drivers.

    To switch a fixture on, it'll set all the brightness channels for a fixture to full.

    From the first light() until close(), every universe is sent over and over, changed or not:
    devices expect a constant stream, and some go dark without one. It also makes up for a lost packet.

    https://art-net.org.uk/art-net-specification/
    """

    # saved in projects: never rename it
    name = "ArtNet"

    settings = [
        (
            "server",
            "Server",
            "255.255.255.255",
            "Your controller's IP address or host name. 255.255.255.255 sends to "
            "every device on the network.",
        ),
        (
            # saved in projects, when it was a number: never rename it
            "channels_per_fixture",
            "LED type",
            "RGB",
            "If one LED lights in the wrong color along with part of the next, "
            "try the other one.",
            tuple(LED_TYPES),
            tuple((channels, led_type) for led_type, channels in LED_TYPES.items()),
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
            0,
            "The universe the first LED is in. Art-Net counts from 0, so if your "
            "controller counts from 1, take 1 off.",
        ),
    ]

    def __init__(
        self,
        server: str,
        channels_per_fixture: str,
        fixture_count: int,
        base_universe: int,
    ):
        # checked before the socket opens: the buffers are sized from these
        fixtures = counted("Total fixture count", fixture_count, 1, MAX_LED_ID)
        base = counted("Base universe", base_universe, FIRST_UNIVERSE, LAST_UNIVERSE)
        channels = LED_TYPES[channels_per_fixture]
        per_universe = CHANNELS_PER_UNIVERSE // channels
        needed = -(-fixtures // per_universe)  # rounded up
        last = base + needed - 1
        if last > LAST_UNIVERSE:
            raise RuntimeError(
                f"ArtNet backend failed to start as {fixtures} fixtures from universe "
                f"{base} run to universe {last}, past Art-Net's last, {LAST_UNIVERSE}"
            )

        address = find_address(server)

        self.fixture_count = fixtures
        self.channels = channels
        self.per_universe = per_universe
        self.address = address
        self.sequence = 0
        self.lit = None  # the fixture lit, if one is
        self.changed = False  # light() has sent a round since the last turn
        # one for each universe, dark until light() is told otherwise
        self.universes = [dmx_packet(base + each) for each in range(needed)]
        self.lock = Lock()  # for everything above, and the socket
        self.closing = Event()
        # not started until light(): until then another show is left running
        self.stream = Thread(target=self.keep_sending, daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # or macOS and Linux refuse to send to a broadcast address, as the default is
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

    def send_packet(self, packet: bytearray):
        self.sock.sendto(packet, (self.address, PORT))

    def send_round(self) -> None:
        """Every universe, then an ArtSync. Call it holding the lock."""
        # the same for a whole round, as each universe is put in order on its
        # own. 1 to 255: 0 says not to
        self.sequence = self.sequence % 255 + 1
        for packet in self.universes:
            packet[SEQUENCE] = self.sequence
            self.send_packet(packet)
        self.send_packet(SYNC_PACKET)

    def take_turn(self) -> None:
        """A round, unless light() has just sent one: both would be over the
        44 a second DMX can do, with a scan changing LEDs 30 times a second."""
        with self.lock:
            if not self.changed:
                self.send_round()
            self.changed = False

    def keep_sending(self) -> None:
        failing = False  # so a dead link is logged once
        while not self.closing.wait(ROUND_SECONDS):
            try:
                self.take_turn()
            except OSError as failure:
                # only said here: the next light() raises it, if it's still so
                if not failing:
                    logger.warning("could not send Art-Net: %s", failure)
                failing = True
            else:
                failing = False

    def close(self) -> None:
        self.closing.set()
        if self.stream.is_alive():
            self.stream.join()
        self.sock.close()

    def set_fixture(self, fixture: int, level: int) -> None:
        universe, position = divmod(fixture, self.per_universe)
        first = CHANNELS_START + position * self.channels
        channels = slice(first, first + self.channels)
        self.universes[universe][channels] = bytes([level] * self.channels)

    def light(self, led_id: int | None) -> None:
        if led_id is not None and not 0 <= led_id < self.fixture_count:
            raise IndexError(f"there is no fixture {led_id}")

        with self.lock:
            if self.lit is not None:
                self.set_fixture(self.lit, 0)
            if led_id is not None:
                self.set_fixture(led_id, 255)
            self.lit = led_id
            # now, rather than when the next round is due
            self.send_round()
            self.changed = True

        if self.stream.ident is None:
            self.stream.start()
