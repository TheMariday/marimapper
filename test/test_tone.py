import numpy as np
import pytest

from marimapper import palette, tone


def test_on_screen_is_what_viser_showed():
    """Greys read back off viser's canvas, lit at the 1.8 the scene had before
    and sent as they were: if viser or three.js change how they light or
    tone map, this says so."""
    sent = [16, 32, 64, 96, 128, 160, 192, 224, 255]
    seen = [37, 67, 111, 141, 162, 177, 188, 197, 204]
    lit = tone.LIT
    try:
        tone.LIT = 1.8 / np.pi
        shown = [tone.on_screen([v, v, v])[0] for v in sent]
        red = tone.on_screen([255, 0, 0])
    finally:
        tone.LIT = lit

    assert np.allclose(shown, seen, atol=1)
    assert np.allclose(red, [213, 0, 8], atol=1)


@pytest.mark.parametrize(
    "color",
    [palette.GREEN, palette.RED, palette.GREY, palette.WHITE, (204, 204, 204)],
)
@pytest.mark.parametrize("shade", [1.0, 0.35])
def test_a_colour_sent_through_shown_as_shows_as_asked(color, shade):
    wanted = np.round(np.array(color) * shade).astype(np.uint8)

    sent = tone.shown_as([wanted])

    # sent as whole numbers, and a green's red at the edge of what ACES reaches
    assert np.abs(tone.on_screen(sent[0]) - wanted).max() <= 6


def test_one_ace_cannot_reach_gets_the_nearest_it_can():
    """A strong yellow's blue can't go below about 120 through ACES."""
    shown = tone.on_screen(tone.shown_as([palette.YELLOW])[0])

    assert np.abs(shown[:2] - palette.YELLOW[:2]).max() <= 4
    assert shown[2] < 130


def test_shown_as_keeps_each_row_s_colour():
    colors = np.array([palette.GREEN, palette.RED, palette.GREEN], dtype=np.uint8)

    sent = tone.shown_as(colors)

    assert sent.dtype == np.uint8 and sent.shape == (3, 3)
    assert np.array_equal(sent[0], sent[2])
    assert not np.array_equal(sent[0], sent[1])
