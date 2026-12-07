"""The Reconstruction tab's strip: a stripe per LED, lowest to highest of every
scan, in the colour of what became of it. See palette.

    dark grey   no enabled scan swept it
    grey        swept, never seen
    yellow      seen by one camera, not reconstructed
    red         seen by more than one camera, still not reconstructed
    green       reconstructed
    blue        gap filled or merged

Disabled scans count for nothing, as in the reconstruction: only the span
includes them, so the strip lines up with the Scans tab's.
"""

from collections import Counter

import numpy as np

from marimapper import palette
from marimapper.led import get_color
from marimapper.ui import ranges, scans
from marimapper.ui.custom_ui_elements import stretched
from marimapper.utils import Same, same_each


def swept_by(scan) -> list:
    """What a scan swept."""
    return ranges.selection(scan.scan_range)


def status_image(span, swept, cameras: dict, info: dict) -> np.ndarray:
    """One row, a pixel per LED of span. swept: LEDs an enabled scan swept;
    cameras: led id -> how many enabled scans saw it; info: led id -> its
    LEDInfo in the map."""
    first, last = span
    width = max(1, last - first + 1)
    strip = np.empty((1, width, 3), dtype=np.int64)
    strip[:] = palette.STRIP_SKIPPED

    def paint(led_ids, colour):
        ids = np.fromiter(led_ids, dtype=np.int64)
        columns = ids - first
        strip[0, columns[(columns >= 0) & (columns < width)]] = colour

    paint(swept, palette.STRIP_PENDING)
    paint((led for led, n in cameras.items() if n == 1), palette.YELLOW)
    paint((led for led, n in cameras.items() if n >= 2), palette.RED)
    for kind in set(info.values()):
        paint((led for led, its in info.items() if its is kind), get_color(kind))

    # every other stripe a shade down, as on the scan strips
    strip[:, 1::2] = np.round(strip[:, 1::2] * 0.8)
    return strip


class StatusStrip:
    """The strip, drawn again only when the map, the scans or the capture change."""

    def __init__(self, gui):
        self.image = gui.add_image(stretched(status_image((0, 0), (), {}, {})))
        self.image.visible = False
        self._drawn_from = None

    def render(self, state, leds_3d, capture=None) -> None:
        key = (
            Same(leds_3d),
            same_each(state.scans),
            None if capture is None else (capture.view_id, capture.found()),
        )
        if key == self._drawn_from:
            return

        self._drawn_from = key
        shown = bool(state.scans) or capture is not None
        if self.image.visible != shown:
            self.image.visible = shown
        if shown:
            self.image.image = stretched(self.draw(state, leds_3d, capture))

    @staticmethod
    def draw(state, leds_3d, capture=None) -> np.ndarray:
        active = state.active_scans()
        swept = {led for scan in active for led in swept_by(scan)}
        seen = [{d.led_id for d in scan.detections} for scan in active]
        low, high = scans.span(state) if state.scans else (None, None)

        if capture is not None:
            swept.update(capture.led_ids)
            seen.append({d.led_id for d in capture.detections})
            if capture.led_ids:
                ends = (min(capture.led_ids), max(capture.led_ids))
                low = ends[0] if low is None else min(low, ends[0])
                high = ends[1] if high is None else max(high, ends[1])

        cameras = Counter()
        for led_ids in seen:
            cameras.update(led_ids)
        info = leds_3d.info()

        span = (low or 0, high or 0)
        return status_image(span, swept, cameras, info)


# the Gaps folder lists this many, largest first, and counts the rest
GAPS_LISTED = 20


def gaps(state, leds_3d) -> list:
    """Runs of LEDs an enabled scan swept that aren't in the map, as (first,
    last), the longest first and, among equals, the lowest. LEDs no scan
    swept are no gap: skipped on purpose, or past the end of the strip."""
    swept = {led for scan in state.active_scans() for led in swept_by(scan)}
    missing = sorted(swept - {int(led) for led in leds_3d.ids})

    runs = []
    for led in missing:
        if runs and led == runs[-1][1] + 1:
            runs[-1][1] = led
        else:
            runs.append([led, led])
    return sorted(
        ((first, last) for first, last in runs), key=lambda r: (r[0] - r[1], r[0])
    )


def gap_line(first: int, last: int) -> str:
    """- 40-52 (13 LEDs), or - 7 (1 LED)."""
    count = last - first + 1
    named = str(first) if count == 1 else f"{first}-{last}"
    return f"- {named} ({count} LED{'' if count == 1 else 's'})"


def gaps_text(runs: list) -> str:
    if not runs:
        return "No gaps: every LED a scan swept is in the map."
    lines = [gap_line(first, last) for first, last in runs[:GAPS_LISTED]]
    rest = runs[GAPS_LISTED:]
    if rest:
        leds = sum(last - first + 1 for first, last in rest)
        lines.append(f"- and {len(rest)} smaller, {leds} LEDs between them")
    return "\n".join(lines)


class GapList:
    """The Gaps folder: worked out again only when the map or the scans change."""

    def __init__(self, gui):
        self.folder = gui.add_folder("Gaps", expand_by_default=False, visible=False)
        with self.folder:
            self.text = gui.add_markdown("")
        self._drawn_from = None

    def render(self, state, leds_3d) -> None:
        key = (Same(leds_3d), same_each(state.scans))
        if key == self._drawn_from:
            return
        self._drawn_from = key

        shown = bool(state.active_scans())
        if self.folder.visible != shown:
            self.folder.visible = shown
        if not shown:
            return
        runs = gaps(state, leds_3d)
        self.folder.label = f"Gaps ({len(runs)})"
        self.text.content = gaps_text(runs)
