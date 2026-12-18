from typing import Callable, Optional, Tuple

import viser
import numpy as np
import cv2

from marimapper.ui.commands import from_a_person
from marimapper.ui.ui_style import Color


def set_value(handle, value):
    """Write a widget only when it would change: writing always fights typing."""
    if handle.value != value:
        handle.value = value


def bind(handle, state, field_name: str, read=lambda value: value):
    """Somebody changing the widget writes the state; read turns what it
    shows into what is kept."""

    @handle.on_update
    @from_a_person
    def _(event):
        setattr(state, field_name, read(handle.value))


# what markdown or HTML would make something of, as entities. me@par.gdtf,
# www.par.com and https://par are made links even as entities: those marks
# go in a piece of their own, which no link is found across
MARKUP = str.maketrans(
    {mark: f"&#{ord(mark)};" for mark in "&<>*_`[]\\~|"}
    | {mark: f"<span>{mark}</span>" for mark in "@.:"}
)


def literal(text: str) -> str:
    """Text for a markdown widget to show as it is, whatever is in it."""
    return text.translate(MARKUP)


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


# long enough to read after looking up from the LEDs
TOAST_SECONDS = 60

STRIP_HEIGHT = 32
STRIP_WIDTH = 640


# a stripe for the LED lit right now, in place of True or False
LIT = "lit"


def progress_image(leds, found: dict, span=None, lit=None) -> np.ndarray:
    """A stripe per LED, lowest to highest, coloured by whether each was found.

    LEDs inside the range but not asked for are darker; lit, the LED lit right
    now, is white. span draws across another extent instead of its own, so
    rows of strips compare.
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
        strip[0, ids[seen] - first] = Color.FOUND
        strip[0, ids[~seen] - first] = Color.MISSED

    # every other stripe a shade down, so you can count them
    strip[:, 1::2] = np.round(strip[:, 1::2] * 0.8)

    # never dimmed: it is the one to find at a glance
    if lit is not None and 0 <= lit - first < width:
        strip[0, lit - first] = Color.LIT
    return strip


def stripe_colour(column: int, found) -> np.ndarray:
    """found: True, False, None for not reached yet, or LIT."""
    shade = {
        True: Color.FOUND,
        False: Color.MISSED,
        None: Color.PENDING,
        LIT: Color.LIT,
    }
    colour = np.array(shade[found], dtype=np.int64)
    dimmed = column % 2 and found is not LIT
    return np.round(colour * 0.8).astype(np.int64) if dimmed else colour


def stretched(strip: np.ndarray) -> np.ndarray:
    """The strip at the size it is shown, one hard edge per LED."""
    return cv2.resize(
        strip, (STRIP_WIDTH, STRIP_HEIGHT), interpolation=cv2.INTER_NEAREST
    )


def marked(led_ids, span, color) -> np.ndarray:
    """A strip over span with these LEDs marked, at the size it is shown. Each
    one shows, however many LEDs share a column: stretched() would lose them."""
    first, last = span
    columns = (np.fromiter(led_ids, dtype=np.int64) - first) * STRIP_WIDTH
    strip = np.full((STRIP_HEIGHT, STRIP_WIDTH, 3), Color.SKIPPED, dtype=np.uint8)
    strip[:, columns // (last - first + 1)] = color
    return strip


class CustomProgress:
    """A stripe per LED, from the lowest asked for to the highest."""

    def __init__(self, gui):
        self.image = gui.add_image(np.zeros((64, 640, 3), dtype=np.uint8))
        self.drawn = np.zeros((1, 3), dtype=np.uint8)
        self.leds = []
        self.selected = set()
        self.data = {}
        self.lit = None
        self.update()

    def show(self, led_ids):
        """Draw a selection as it is typed: between scans, all still to look at."""
        led_ids = list(led_ids)
        if led_ids == self.leds and not self.data and self.lit is None:
            return  # an image re-encoded for nothing, every render

        self.leds = led_ids
        self.selected = set(led_ids)
        self.data = {}
        self.lit = None
        self.update()

    def sweep(self, led_ids, results: dict, lit=None):
        """Draw a scan as it goes, repainting only what changed. lit: the LED
        lit right now, if any."""
        led_ids = list(led_ids)
        if led_ids == self.leds:
            changed = {
                led: found
                for led, found in results.items()
                if self.data.get(led) != found
            }
            if not changed and len(results) == len(self.data) and lit == self.lit:
                return
            if self.data.keys() <= results.keys():
                self.data = dict(results)
                if self.lit is not None and self.lit != lit:
                    # back to what it is underneath
                    changed.setdefault(self.lit, results.get(self.lit))
                if lit is not None:
                    changed[lit] = LIT
                self.lit = lit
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
        self.lit = lit
        self.update()

    def paint(self, changed: dict) -> None:
        """Recolour only these LEDs' stripes, and send the strip."""
        first = min(self.leds, default=0)
        for led_id, found in changed.items():
            column = led_id - first
            if 0 <= column < len(self.drawn):
                self.drawn[column] = stripe_colour(column, found)
        self.image.image = stretched(self.drawn[np.newaxis])

    def update(self):
        strip = progress_image(self.leds, self.data, lit=self.lit)
        self.drawn = strip[0]  # one pixel per LED, before it is stretched
        self.image.image = stretched(strip)


def get_confirmation(client, message, yes_lambda, no_lambda=None, color=Color.DEFAULT):

    with client.gui.add_modal(message) as modal:
        client.gui.add_button("Yes", color=Color.YES, icon=viser.Icon.CHECK).on_click(
            lambda _: on_click(True)
        )
        client.gui.add_button("No", color=Color.NO, icon=viser.Icon.X).on_click(
            lambda _: on_click(False)
        )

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
            client.add_notification(
                message, body="", auto_close_seconds=TOAST_SECONDS, color=color
            )
        if modal:
            with client.gui.add_modal(message) as modal_handle:
                client.gui.add_button(
                    "OK", color=Color.CONFIRM, icon=viser.Icon.CHECK
                ).on_click(lambda _, handle=modal_handle: handle.close())


# a dialog, and the browsers it is up in


class PerBrowser:
    def __init__(self, limit: Optional[int] = None):
        """limit: how many browsers may have it up at once. None is no limit."""
        self._limit = limit
        self._open: dict = {}  # browser -> the modal it was shown

    @staticmethod
    def _key(client):
        return getattr(client, "client_id", client)

    def show(self, client, build: Callable) -> bool:
        """Put it up in this browser via build(client) -> modal, once. True if it went."""
        if client is None:
            return False  # our own writes have no browser
        if self._key(client) in self._open:
            return False
        if self._limit is not None and len(self._open) >= self._limit:
            return False

        self._open[self._key(client)] = build(client)
        return True

    def shown_in(self, client) -> bool:
        return client is not None and self._key(client) in self._open

    def any(self) -> bool:
        return bool(self._open)

    def gone(self, client) -> bool:
        """A browser has left, taking its modal with it. True if it had one."""
        return self._open.pop(self._key(client), None) is not None

    def close_all(self) -> None:
        for modal in self._open.values():
            try:
                modal.close()
            except Exception:  # its browser has gone, and the modal with it
                pass
        self._open = {}
