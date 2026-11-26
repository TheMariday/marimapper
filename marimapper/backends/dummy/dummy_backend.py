from functools import partial


def factory(led_count):
    return partial(Backend, int(led_count))


class Backend:

    def __init__(self, led_count: int = 0):
        self._led_count = led_count

    def get_led_count(self):
        return self._led_count

    def set_led(self, led_index: int, on: bool):
        pass
