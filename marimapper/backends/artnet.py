import socket
from time import sleep
import enum

from marimapper.led import MAX_LED_ID

# a universe's DMX channels; a fixture never straddles two
CHANNELS_PER_UNIVERSE = 512
# Art-Net's port address is 15 bits: net, sub-net and universe together
MAX_UNIVERSE = 0x7FFF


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
    return max(1, -(-fixture_count // per))


def is_broadcast(address: str) -> bool:
    """255.255.255.255, or a subnet's broadcast such as 192.168.1.255."""
    return address.strip().endswith(".255")


class OpCode(enum.Enum):
    # Abridged list of Art-Net OpCodes
    ArtDMX = 0x5000
    ArtSync = 0x5200


class Backend:
    """Backend for Art-Net devices.

    This backend assumes your fixtures are on consecutive Art-Net universes, with no gaps, and that
    they only have brightness channels. This should work with most common Art-Net LED drivers.

    To switch a fixture on, it'll set all the brightness channels for a fixture to full.

    https://art-net.org.uk/art-net-specification/
    """

    # saved in projects: never rename it
    name = "ArtNet"

    settings = [
        ("fixture_count", "Fixtures", 160),
        ("base_universe", "Base universe", 0),
        ("channels_per_fixture", "Channels per fixture", 4),
        ("server", "Server", "255.255.255.255"),
        ("broadcast", "Broadcast", False),
    ]

    # Art-Net implementation constants
    UDP_PORT = 6454
    ARTNET_VERSION = 14

    def __init__(
        self,
        fixture_count: int,
        base_universe: int,
        channels_per_fixture: int,
        server: str,
        broadcast: bool,
    ):
        # checked before the socket opens: the buffers are sized from these
        fixtures = _counted("Fixtures", fixture_count)
        base = _counted("Base universe", base_universe, highest=MAX_UNIVERSE)
        channels = _counted(
            "Channels per fixture",
            channels_per_fixture,
            CHANNELS_PER_UNIVERSE,
            lowest=1,
        )
        last = base + universes_needed(fixtures, channels) - 1
        if last > MAX_UNIVERSE:
            raise RuntimeError(
                f"ArtNet backend failed to start as {fixtures} fixtures from universe "
                f"{base} run to universe {last}, past Art-Net's last, {MAX_UNIVERSE}"
            )

        self.fixture_count = fixtures
        self.base_universe = base
        self.channels_per_fixture = channels
        self.server_address = server
        self.sequence = 0
        self.last = None  # the last fixture lit
        self.cleared = False  # whether every universe has been sent dark yet
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # a broadcast address can't be sent to without it: the defaults,
        # 255.255.255.255 with the box unticked, refused every packet
        if bool(broadcast) or is_broadcast(server):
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

    def send_universe(self, universe: int, channels: list[int]) -> None:
        packet = self.get_artdmx_packet(universe, channels, self.sequence)
        self.send_packet(packet)
        self.sequence = (self.sequence + 1) % 256

    def close(self) -> None:
        self.sock.close()

    def light(self, led_id: int | None) -> None:
        if led_id is not None and not 0 <= led_id < self.fixture_count:
            raise IndexError(f"there is no fixture {led_id}")

        # only the universes either fixture is on: every other one is already
        # dark, as only one fixture is ever lit. The first time, what the
        # controller was showing isn't known, so every universe goes dark
        per_universe = fixtures_per_universe(self.channels_per_fixture)
        if self.cleared:
            universes = set()
        else:
            needed = universes_needed(self.fixture_count, self.channels_per_fixture)
            universes = set(range(needed))
            self.cleared = True
        # the last one lit, even if it should be out: an "off" asked for
        # again is one that was lost, so it is sent again
        if self.last is not None:
            universes.add(self.last // per_universe)
        if led_id is not None:
            universes.add(led_id // per_universe)
            self.last = led_id

        frames = {universe: [0] * CHANNELS_PER_UNIVERSE for universe in universes}
        if led_id is not None:
            universe, position = divmod(led_id, per_universe)
            first = position * self.channels_per_fixture
            for c in range(self.channels_per_fixture):
                frames[universe][first + c] = 255

        # Some Art-Net devices expect a constant stream of data and won't immediately update
        # if they only see a single packet. Ideally we would spawn a separate thread and keep sending
        # packets at 40Hz, but this works on my hardware, although it slows things down a bit.
        for _ in range(0, 5):
            for universe in sorted(frames):
                self.send_universe(universe, frames[universe])
            sleep(0.05)

        # Send an ArtSync packet for good measure, although I'm not sure many devices actually use it.
        self.send_packet(self.get_artsync_packet())
