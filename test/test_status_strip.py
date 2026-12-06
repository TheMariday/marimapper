"""The Reconstruction tab's strip: every LED, in the colour of what became of it."""

from dataclasses import replace

import numpy as np

from marimapper import palette
from marimapper.led import LEDInfo, LedMap
from marimapper.ui import ranges
from marimapper.ui.capture import Capture
from marimapper.ui.state import Detection, MMState, Scan
from marimapper.ui.status_strip import StatusStrip


def a_scan(view_id, swept, seen, **changes):
    detections = [Detection(led_id, 0.5, 0.5) for led_id in seen]
    return replace(
        Scan(view_id=view_id, scan_range=swept, detections=detections), **changes
    )


def shades(strip):
    """Each stripe's colour, undoing the every-other-one dimming."""
    colours = []
    for column, pixel in enumerate(strip[0]):
        pixel = tuple(int(c) for c in pixel)
        if column % 2:
            for shade in (
                palette.STRIP_SKIPPED,
                palette.STRIP_PENDING,
                palette.YELLOW,
                palette.RED,
                palette.GREEN,
                palette.BLUE,
            ):
                if tuple(int(c) for c in np.round(np.array(shade) * 0.8)) == pixel:
                    pixel = shade
                    break
        colours.append(pixel)
    return colours


def test_each_led_is_in_its_status_s_colour():
    state = MMState()
    state.scans = [a_scan(0, "0-7", [2, 3, 4, 5, 6]), a_scan(1, "0-7", [3, 5, 6])]
    leds = LedMap.of(
        {4: (1, 0, 0), 5: (1, 0, 0), 6: (1, 0, 0)},
        kinds={5: LEDInfo.INTERPOLATED, 6: LEDInfo.MERGED},
    )

    drawn = shades(StatusStrip.draw(state, leds))

    assert drawn == [
        palette.STRIP_PENDING,  # swept, never seen
        palette.STRIP_PENDING,
        palette.YELLOW,  # one camera
        palette.RED,  # two cameras, not reconstructed
        palette.GREEN,
        palette.BLUE,  # gap filled
        palette.BLUE,  # merged
        palette.STRIP_PENDING,
    ]


def test_leds_no_enabled_scan_swept_are_dark_and_disabled_scans_count_for_nothing():
    state = MMState()
    state.scans = [
        a_scan(0, "0-1", [0]),
        a_scan(1, "0-3", [0, 3], enabled=False),
    ]

    drawn = shades(StatusStrip.draw(state, LedMap.empty()))

    # the span still reaches the disabled scan's end, as the Scans tab's does
    assert drawn == [
        palette.YELLOW,
        palette.STRIP_PENDING,
        palette.STRIP_SKIPPED,
        palette.STRIP_SKIPPED,
    ]


def test_the_scan_in_flight_is_drawn_as_it_goes():
    """Before it is saved there is no scan in the project to draw it from."""
    state = MMState()
    state.scans = [a_scan(0, "0-1", [0, 1])]
    capture = Capture(view_id=1, name="x", led_ids=ranges.parse("1-3"))
    capture.detected(1, (0.5, 0.5))
    capture.detected(2, (0.5, 0.5))

    drawn = shades(StatusStrip.draw(state, LedMap.empty(), capture))

    assert drawn == [
        palette.YELLOW,  # the saved scan alone
        palette.RED,  # both
        palette.YELLOW,  # the scan in flight alone
        palette.STRIP_PENDING,  # still to be swept
    ]
