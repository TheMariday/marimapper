from marimapper.backends.fadecandy import opc
from functools import partial

# one Fadecandy board: 8 outputs of 64 LEDs. A server driving several takes more
DEFAULT_LED_COUNT = 64
MAX_LED_COUNT = 8 * 512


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


class Backend:
    def __init__(self, uri: str, led_count: int = DEFAULT_LED_COUNT):
        self.client = opc.Client(uri)
        self.led_count = counted(led_count)
        self.buffer = [(0, 0, 0) for _ in range(self.led_count)]
        # the client says nothing of a server that isn't there, and every LED
        # was then simply never seen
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
