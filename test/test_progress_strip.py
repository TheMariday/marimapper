"""The scan progress strip: one stripe per LED, coloured as results land.

Built on its own here: it is a viser image and some numpy, and nothing about
it depends on the sidebar it sits in.
"""

import numpy as np
import pytest
import viser

from marimapper.ui.custom_ui_elements import CustomProgress


@pytest.fixture
def progress():
    server = viser.ViserServer(port=0, verbose=False)
    try:
        yield CustomProgress(server.gui)
    finally:
        server.stop()


def _strip(progress):
    """The strip as it was drawn, one row, before it was stretched to 640."""
    return progress.drawn


def _shade(strip, column):
    """The colour of a stripe, undoing the every-other-one dimming: whichever
    of the strip's colours, dimmed as the strip dims them, it matches."""
    import numpy as np

    from marimapper.ui.ui_style import Color

    pixel = tuple(int(channel) for channel in strip[column])
    if not column % 2:
        return pixel
    shades = (Color.SKIPPED, Color.PENDING, Color.MISSED, Color.FOUND, Color.LIT)
    for shade in shades:
        if tuple(int(c) for c in np.round(np.array(shade) * 0.8)) == pixel:
            return shade
    return pixel


def test_the_strip_spans_the_whole_selection(progress):
    """0-100,200-300 draws 301 stripes, not 202 -- the gap stays visible."""
    from marimapper.ui.ranges import parse

    progress.start(parse("0-100,200-300"))

    assert _strip(progress).shape[0] == 301
    assert progress.image.image.shape[1] == 640  # always drawn full width


def test_leds_nobody_asked_for_are_darker(progress):
    from marimapper.ui.ranges import parse
    from marimapper.ui.ui_style import Color

    progress.start(parse("0-100,200-300"))

    strip = _strip(progress)
    assert _shade(strip, 100) == Color.PENDING  # the last one asked for
    assert _shade(strip, 101) == Color.SKIPPED  # the first one in the gap
    assert _shade(strip, 199) == Color.SKIPPED
    assert _shade(strip, 200) == Color.PENDING
    assert sum(1 for i in range(301) if _shade(strip, i) == Color.SKIPPED) == 99


def test_the_strip_starts_at_the_lowest_led_asked_for(progress):
    from marimapper.ui.ranges import parse
    from marimapper.ui.ui_style import Color

    progress.start(parse("100-102"))

    strip = _strip(progress)
    assert strip.shape[0] == 3  # not 103
    assert _shade(strip, 0) == Color.PENDING


def test_results_land_against_the_right_led(progress):
    from marimapper.ui.ui_style import Color

    progress.start([0, 45, 100])

    progress.set(45, True)

    assert progress.data == {45: True}
    assert _shade(_strip(progress), 45) == Color.FOUND


def test_an_led_that_was_not_found_is_marked_differently(progress):
    from marimapper.ui.ui_style import Color

    progress.start([0, 1, 2])

    progress.set(1, False)

    assert _shade(_strip(progress), 1) == Color.MISSED


def test_an_led_outside_the_scan_is_ignored(progress):
    progress.start([0, 45])

    progress.set(999, True)  # inside the span, but not asked for

    assert progress.data == {}


def test_starting_a_scan_clears_the_last_one(progress):
    progress.start([0, 1])
    progress.set(0, True)

    progress.start([5, 6])

    assert progress.data == {}
    assert progress.leds == [5, 6]


def test_an_empty_scan_still_draws(progress):

    progress.start([])

    assert progress.image.image.shape[1] == 640


def test_a_new_result_recolours_only_its_own_stripe(progress):
    """A scan reports one LED at a time; every stripe redrawn per LED grew
    with the square of the strip."""
    import numpy as np

    from marimapper.ui.custom_ui_elements import progress_image

    leds = list(range(10))
    progress.start(leds)
    before = progress.drawn.copy()

    progress.sweep(leds, {3: True})

    changed = np.flatnonzero((progress.drawn != before).any(axis=1))
    assert changed.tolist() == [3]
    assert np.array_equal(progress.drawn, progress_image(leds, {3: True})[0])


def test_painted_one_by_one_it_matches_drawing_it_whole(progress):
    import numpy as np

    from marimapper.ui.custom_ui_elements import progress_image

    leds = [0, 1, 2, 5, 6, 9]  # a hole in it, odd and even columns
    progress.start(leds)
    results = {}

    for led in leds:
        results[led] = led % 2 == 0
        progress.sweep(leds, dict(results))
        assert np.array_equal(progress.drawn, progress_image(leds, results)[0]), led


def test_results_taken_away_redraw_it_whole(progress):
    """Only additions can be painted in; anything else starts again."""
    import numpy as np

    from marimapper.ui.custom_ui_elements import progress_image

    leds = list(range(5))
    progress.start(leds)
    progress.sweep(leds, {0: True, 1: False})

    progress.sweep(leds, {0: True})

    assert progress.data == {0: True}
    assert np.array_equal(progress.drawn, progress_image(leds, {0: True})[0])


def test_the_led_lit_now_is_white_and_moves_on(progress):
    from marimapper.ui.custom_ui_elements import progress_image
    from marimapper.ui.ui_style import Color

    leds = list(range(10))
    progress.sweep(leds, {0: True}, lit=1)
    # on an odd column, and still full white: the lit one is never dimmed
    assert tuple(_strip(progress)[1]) == Color.LIT

    progress.sweep(leds, {0: True, 1: False}, lit=2)

    assert _shade(_strip(progress), 1) == Color.MISSED
    assert tuple(_strip(progress)[2]) == Color.LIT
    assert np.array_equal(
        progress.drawn, progress_image(leds, {0: True, 1: False}, lit=2)[0]
    )
