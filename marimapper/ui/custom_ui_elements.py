from typing import Tuple

import viser
import numpy as np
import cv2

from marimapper.ui.ui_style import Color


def set_prop(handle, name: str, value) -> None:
    """Set a widget property, ignoring a widget a closed modal has removed."""
    try:
        setattr(handle, name, value)
    except RuntimeError:
        pass


class ProgressWrapper:

    def __init__(self, *args):
        self.things = args

    def __enter__(self):
        for thing in self.things:
            set_prop(thing, "disabled", True)

    def __exit__(self, exc_type, exc_val, exc_tb):
        for thing in self.things:
            set_prop(thing, "disabled", False)


STRIP_HEIGHT = 32
STRIP_WIDTH = 640


def progress_image(leds, found: dict, span=None) -> np.ndarray:
    """A stripe per LED, lowest to highest, coloured by whether each was found.

    LEDs inside the range but not asked for are darker. span draws across
    another extent instead of its own, so rows of strips compare.
    """
    leds = np.fromiter(leds, dtype=np.int64)
    if span:
        first, last = span
    else:
        first, last = (int(leds.min()), int(leds.max())) if leds.size else (0, 0)
    width = max(1, last - first + 1)  # an empty selection still needs a strip

    strip = np.empty((1, width, 3), dtype=np.int64)
    strip[:] = Color.SKIPPED

    columns = leds - first
    asked = leds[(columns >= 0) & (columns < width)]
    strip[0, asked - first] = Color.PENDING

    if found and asked.size:
        ids = np.fromiter(found.keys(), dtype=np.int64, count=len(found))
        seen = np.fromiter(found.values(), dtype=bool, count=len(found))
        wanted = np.isin(ids, asked)
        ids, seen = ids[wanted], seen[wanted]
        strip[0, ids[seen] - first] = Color.YES
        strip[0, ids[~seen] - first] = Color.WARNING

    # every other stripe a shade down, so you can count them
    strip[:, 1::2] = np.round(strip[:, 1::2] * 0.8)
    return strip


def stripe_colour(column: int, found: bool) -> np.ndarray:
    colour = np.array(Color.YES if found else Color.WARNING, dtype=np.int64)
    return np.round(colour * 0.8).astype(np.int64) if column % 2 else colour


def stretched(strip: np.ndarray) -> np.ndarray:
    """The strip at the size it is shown, one hard edge per LED."""
    return cv2.resize(
        strip, (STRIP_WIDTH, STRIP_HEIGHT), interpolation=cv2.INTER_NEAREST
    )


class CustomProgress:
    """A stripe per LED, from the lowest asked for to the highest."""

    def __init__(self, gui):
        self.image = gui.add_image(np.zeros((64, 640, 3), dtype=np.uint8))
        self.drawn = np.zeros((1, 3), dtype=np.uint8)
        self.leds = []
        self.selected = set()
        self.data = {}
        self.update()

    def start(self, led_ids):
        self.leds = list(led_ids)
        self.selected = set(self.leds)
        self.data = {}
        self.update()

    def show(self, led_ids, results=None):
        """Draw a selection as it is typed, keeping results it still covers.

        results replaces what it keeps: the last scan's, between scans.
        """
        led_ids = list(led_ids)
        kept = self.data if results is None else results
        data = {led: found for led, found in kept.items() if led in set(led_ids)}
        if led_ids == self.leds and data == self.data:
            return  # an image re-encoded for nothing, every render

        self.leds = led_ids
        self.selected = set(led_ids)
        self.data = data
        self.update()

    def sweep(self, led_ids, results: dict):
        """Draw a scan as it goes, repainting only what changed."""
        led_ids = list(led_ids)
        if led_ids == self.leds:
            changed = {
                led: found
                for led, found in results.items()
                if self.data.get(led) != found
            }
            if not changed and len(results) == len(self.data):
                return
            if self.data.keys() <= results.keys():
                self.data = dict(results)
                self.paint(
                    {
                        led: found
                        for led, found in changed.items()
                        if led in self.selected
                    }
                )
                return

        self.leds = led_ids
        self.selected = set(led_ids)
        self.data = dict(results)
        self.update()

    def clear(self):
        """Forget the last scan's results, keeping the selection drawn."""
        self.data = {}
        self.update()

    def set(self, led_id, success):
        if led_id in self.selected:
            self.data[led_id] = success
            self.paint({led_id: success})

    def paint(self, changed: dict) -> None:
        """Recolour only these LEDs' stripes, and send the strip."""
        first = min(self.leds, default=0)
        for led_id, found in changed.items():
            column = led_id - first
            if 0 <= column < len(self.drawn):
                self.drawn[column] = stripe_colour(column, found)
        self.image.image = stretched(self.drawn[np.newaxis])

    def update(self):
        strip = progress_image(self.leds, self.data)
        self.drawn = strip[0]  # one pixel per LED, before it is stretched
        self.image.image = stretched(strip)


def get_confirmation(client, message, yes_lambda, no_lambda=None, color=Color.DEFAULT):

    with client.gui.add_modal(message) as modal:
        client.gui.add_button("Yes", color=Color.YES).on_click(lambda _: on_click(True))
        client.gui.add_button("No", color=Color.NO).on_click(lambda _: on_click(False))

        def on_click(confirmed):
            modal.close()
            if confirmed:
                if yes_lambda:
                    yes_lambda()
            else:
                if no_lambda:
                    no_lambda()


def notify(
    clients,
    message: str,
    notification: bool = True,
    modal: bool = False,
    color: Tuple[int, int, int] = Color.DEFAULT,
):

    if isinstance(clients, viser.ClientHandle):
        clients = [clients]

    for client in clients:
        if notification:
            client.add_notification(message, body="", auto_close_seconds=5, color=color)
        if modal:
            with client.gui.add_modal(message) as modal_handle:
                client.gui.add_button("Ok", color=Color.CONFIRM).on_click(
                    lambda _, handle=modal_handle: handle.close()
                )
