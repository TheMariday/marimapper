import socket
import struct
from functools import partial

# one Fadecandy board: 8 outputs of 64 LEDs. A server driving several takes more
DEFAULT_LED_COUNT = 64
MAX_LED_COUNT = 8 * 512

# Open Pixel Control: channel, command, length, then the pixels' RGB bytes.
# Channel 0 is every channel; command 0 sets pixel colours.
# http://openpixelcontrol.org/
ALL_CHANNELS = 0
SET_PIXELS = 0
CONNECT_SECONDS = 3.0


def factory(server, led_count=DEFAULT_LED_COUNT):
    return partial(Backend, server, led_count)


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
    def __init__(self, uri: str, led_count: int = DEFAULT_LED_COUNT):
        self.client = OpcClient(uri)
        self.led_count = counted(led_count)
        self.buffer = [(0, 0, 0) for _ in range(self.led_count)]
        # a server that isn't there is said so, rather than every LED never seen
        if not self.client.put_pixels(self.buffer):
            raise ConnectionError(
                f"Could not reach a Fadecandy server at {uri}. Is fcserver running?"
            )

    def get_led_count(self):
        return self.led_count

    def set_led(self, led_index: int, on: bool):
        self.buffer[led_index] = (255, 255, 255) if on else (0, 0, 0)
        # twice: the server interpolates towards each frame, so the second
        # settles it at full rather than on the way there
        for _ in range(2):
            if not self.client.put_pixels(self.buffer):
                raise ConnectionError("Lost the connection to the Fadecandy server")

    def close(self):
        self.client.disconnect()
