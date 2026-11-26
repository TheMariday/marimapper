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


def swept_by(scan) -> list:
    """What a scan swept; imported or older scans, what they saw."""
    return ranges.selection(scan.scan_range) or [d.led_id for d in scan.detections]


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
        self._held = None

    def render(self, state, leds_3d: list, capture=None) -> None:
        key = (
            id(leds_3d),
            tuple(id(scan) for scan in state.scans),
            None if capture is None else (capture.view_id, capture.found()),
        )
        if key == self._drawn_from:
            return

        # held, so the ids in the key cannot be reused meanwhile
        self._drawn_from, self._held = key, (leds_3d, state.scans)
        shown = bool(state.scans) or capture is not None
        if self.image.visible != shown:
            self.image.visible = shown
        if shown:
            self.image.image = stretched(self.draw(state, leds_3d, capture))

    @staticmethod
    def draw(state, leds_3d: list, capture=None) -> np.ndarray:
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
        info = {led.led_id: led.get_info() for led in leds_3d}

        span = (low or 0, high or 0)
        return status_image(span, swept, cameras, info)
