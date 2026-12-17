import enum
import logging
import socket
from threading import Event, Lock, Thread

from marimapper.led import MAX_LED_ID

logger = logging.getLogger(__name__)

# a universe's DMX channels; a fixture never straddles two
CHANNELS_PER_UNIVERSE = 512
# how many of them each LED has
LED_TYPES = {"RGB": 3, "RGBW": 4}
# Art-Net's port address is 15 bits: net, sub-net and universe together
MAX_UNIVERSE = 0x7FFF
# between rounds of every universe: up to 40 a second, under the 44 DMX can do
ROUND_SECONDS = 1 / 40
# where an ArtDMX packet's channels start, and its sequence number is
CHANNELS_START = 18
SEQUENCE = 12


def _counted(label: str, value, highest: int = MAX_LED_ID, lowest: int = 0) -> int:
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


def fixtures_per_universe(channels_per_fixture: int) -> int:
    """As controllers lay them out: 170 RGB fixtures to a universe, not 170
    and two thirds with the next one split across two."""
    return CHANNELS_PER_UNIVERSE // channels_per_fixture


def universes_needed(fixture_count: int, channels_per_fixture: int) -> int:
    per = fixtures_per_universe(channels_per_fixture)
    return -(-fixture_count // per)  # rounded up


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


def is_broadcast(address: str) -> bool:
    """255.255.255.255, or a subnet's broadcast such as 192.168.1.255."""
    return address.endswith(".255")


class OpCode(enum.Enum):
    # Abridged list of Art-Net OpCodes
    ArtDMX = 0x5000
    ArtSync = 0x5200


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
            "broadcast",
            "Broadcast",
            False,
            "Only for a broadcast address that doesn't end in .255. Those that do "
            "work without it.",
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

    # Art-Net implementation constants
    UDP_PORT = 6454
    ARTNET_VERSION = 14

    def __init__(
        self,
        server: str,
        broadcast: bool,
        channels_per_fixture: str,
        fixture_count: int,
        base_universe: int,
    ):
        # checked before the socket opens: the buffers are sized from these
        fixtures = _counted("Total fixture count", fixture_count, lowest=1)
        base = _counted("Base universe", base_universe, highest=MAX_UNIVERSE)
        channels = LED_TYPES[channels_per_fixture]
        last = base + universes_needed(fixtures, channels) - 1
        if last > MAX_UNIVERSE:
            raise RuntimeError(
                f"ArtNet backend failed to start as {fixtures} fixtures from universe "
                f"{base} run to universe {last}, past Art-Net's last, {MAX_UNIVERSE}"
            )

        address = find_address(server)

        self.fixture_count = fixtures
        self.base_universe = base
        self.channels_per_fixture = channels
        self.server_address = address
        self.sequence = 0
        self.lit = None  # the fixture lit, if one is
        self.changed = False  # light() has sent a round since the last turn
        # one for each universe, dark until light() is told otherwise
        dark = [0] * CHANNELS_PER_UNIVERSE
        self.universes = [
            self.get_artdmx_packet(universe, dark, self.sequence)
            for universe in range(universes_needed(fixtures, channels))
        ]
        self.lock = Lock()  # for everything above, and the socket
        self.closing = Event()
        # not started until light(): until then another show is left running
        self.stream = Thread(target=self.keep_sending, daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # a broadcast address can't be sent to without it: the defaults,
        # 255.255.255.255 with the box unticked, refused every packet
        if bool(broadcast) or is_broadcast(address):
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

    def send_packet(self, packet: bytearray):
        self.sock.sendto(packet, (self.server_address, self.UDP_PORT))

    def artnet_header(self, opcode: OpCode) -> bytearray:
        packet = bytearray("Art-Net\0", "utf8")  # Header
        packet.extend(opcode.value.to_bytes(2, byteorder="little"))
        packet.extend(self.ARTNET_VERSION.to_bytes(2, byteorder="big"))
        return packet

    def get_artdmx_packet(
        self, universe: int, channels: list[int], sequence: int
    ) -> bytearray:
        packet = self.artnet_header(OpCode.ArtDMX)
        packet.append(sequence)  # Sequence
        packet.append(0)  # Physical

        # The Art-Net spec defines a more complex split of net/subnet/universe, but that only
        # starts to be a problem with huge setups, so we're merging all that into one universe ID
        # for the moment.
        universe += self.base_universe
        packet.extend(universe.to_bytes(2, byteorder="little"))

        length = len(channels)
        packet.extend(length.to_bytes(2, byteorder="big"))  # Length of data, MSB first
        packet.extend(channels)
        return packet

    def get_artsync_packet(self) -> bytearray:
        packet = self.artnet_header(OpCode.ArtSync)
        packet.extend([0, 0])
        return packet

    def send_round(self) -> None:
        """Every universe, then the ArtSync that tells devices that wait for
        one to show them. Call it holding the lock."""
        # the same for a whole round, as each universe is put in order on its
        # own. 1 to 255: 0 says not to
        self.sequence = self.sequence % 255 + 1
        for packet in self.universes:
            packet[SEQUENCE] = self.sequence
            self.send_packet(packet)
        self.send_packet(self.get_artsync_packet())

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
        per_universe = fixtures_per_universe(self.channels_per_fixture)
        universe, position = divmod(fixture, per_universe)
        first = CHANNELS_START + position * self.channels_per_fixture
        channels = slice(first, first + self.channels_per_fixture)
        self.universes[universe][channels] = bytes([level] * self.channels_per_fixture)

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
