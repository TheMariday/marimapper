import socket
import struct

# one Fadecandy board: 8 outputs of 64 LEDs. A server driving several takes more
DEFAULT_LED_COUNT = 64
MAX_LED_COUNT = 8 * 512

# Open Pixel Control: channel, command, length, then the pixels' RGB bytes.
# Channel 0 is every channel; command 0 sets pixel colours.
# http://openpixelcontrol.org/
ALL_CHANNELS = 0
SET_PIXELS = 0
CONNECT_SECONDS = 3.0


def counted(led_count) -> int:
    try:
        count = int(led_count)
    except (TypeError, ValueError):
        raise RuntimeError(
            "FadeCandy backend failed to start as LEDs is not a number"
        ) from None
    if not 1 <= count <= MAX_LED_COUNT:
        raise RuntimeError(
            f"FadeCandy backend failed to start as LEDs is {count}, "
            f"which is outside 1 to {MAX_LED_COUNT}"
        )
    return count


class OpcClient:
    """Sends frames to an Open Pixel Control server such as fcserver, over
    one connection, made again if it drops."""

    def __init__(self, address: str):
        host, _, port = address.strip().rpartition(":")
        if not host or not port.isdigit():
            raise RuntimeError(
                f"FadeCandy backend failed to start as {address!r} is not host:port"
            )
        self.address = (host, int(port))
        self.connection = None

    def put_pixels(self, pixels: list) -> bool:
        """Send one frame. False if the server can't be reached."""
        data = bytes(min(255, max(0, int(value))) for rgb in pixels for value in rgb)
        frame = struct.pack(">BBH", ALL_CHANNELS, SET_PIXELS, len(data)) + data
        try:
            if self.connection is None:
                self.connection = socket.create_connection(
                    self.address, timeout=CONNECT_SECONDS
                )
            self.connection.sendall(frame)
            return True
        except OSError:
            self.disconnect()
            return False

    def disconnect(self) -> None:
        if self.connection is not None:
            self.connection.close()
            self.connection = None


class Backend:
    # saved in projects: never rename it
    name = "FadeCandy"
    settings = [
        ("server", "Server", "localhost:7890", "host:port of the server."),
        (
            "led_count",
            "LEDs",
            DEFAULT_LED_COUNT,
            "How many LEDs the server drives: 64 per output, 512 on one board.",
        ),
    ]

    def __init__(self, server: str, led_count: int = DEFAULT_LED_COUNT):
        self.client = OpcClient(server)
        self.led_count = counted(led_count)
        self.buffer = [(0, 0, 0) for _ in range(self.led_count)]
        self.lit = None  # the one LED lit; dark from the first frame on
        # a server that isn't there is said so, rather than every LED never seen
        if not self.client.put_pixels(self.buffer):
            raise ConnectionError(
                f"Could not reach a Fadecandy server at {server}. Is fcserver running?"
            )

    def light(self, led_id: int | None) -> None:
        if led_id is not None and not 0 <= led_id < self.led_count:
            raise IndexError(f"the Fadecandy server drives no LED {led_id}")
        if self.lit is not None:
            self.buffer[self.lit] = (0, 0, 0)
        if led_id is not None:
            self.buffer[led_id] = (255, 255, 255)
        self.lit = led_id
        # twice: the server interpolates towards each frame, so the second
        # settles it at full rather than on the way there
        for _ in range(2):
            if not self.client.put_pixels(self.buffer):
                raise ConnectionError("Lost the connection to the Fadecandy server")

    def close(self):
        self.client.disconnect()
