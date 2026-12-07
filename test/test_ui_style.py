"""The panel's colours: numbers in the map's LED colours, as readable as its text."""

import pytest

from marimapper import palette
from marimapper.ui.ui_style import (
    GAP_FILLED_TEXT,
    MERGED_TEXT,
    PANEL_BACKGROUND,
    PANEL_TEXT,
    RECONSTRUCTED_TEXT,
    as_bright_as,
    colored_number,
    luminance,
)


def contrast(a, b) -> float:
    lighter, darker = sorted((luminance(a), luminance(b)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def rgb_of(hex_text: str) -> tuple:
    return tuple(int(hex_text[i : i + 2], 16) for i in (1, 3, 5))


@pytest.mark.parametrize("color", [RECONSTRUCTED_TEXT, GAP_FILLED_TEXT, MERGED_TEXT])
def test_a_colored_number_reads_as_easily_as_the_text(color):
    """Pure magenta was half as contrasty as the text; pure green and aqua more."""
    text = contrast(PANEL_TEXT, PANEL_BACKGROUND)

    assert contrast(rgb_of(color), PANEL_BACKGROUND) == pytest.approx(text, rel=0.02)


@pytest.mark.parametrize(
    "led, color",
    [
        (palette.GREEN, RECONSTRUCTED_TEXT),
        (palette.BLUE, GAP_FILLED_TEXT),
        (palette.BLUE, MERGED_TEXT),
    ],
)
def test_a_colored_number_keeps_its_led_colour_s_hue(led, color):
    """Brighter or darker, but the channels that lead still lead."""
    shown = rgb_of(color)
    leading = [i for i, c in enumerate(led) if c == max(led)]

    assert min(shown[i] for i in leading) > max(
        shown[i] for i in range(3) if i not in leading
    )


def test_matching_brightness_works_both_ways():
    darker, brighter = (30, 0, 60), (255, 255, 0)
    want = luminance(PANEL_TEXT)

    assert luminance(as_bright_as(darker)) == pytest.approx(want, rel=0.02)
    assert luminance(as_bright_as(brighter)) == pytest.approx(want, rel=0.02)


def test_a_colored_number_is_bold_and_coloured():
    assert colored_number(7, "#123456") == (
        '<span style="color: #123456"><strong>7</strong></span>'
    )


def test_the_logo_is_shipped_and_sent_inline():
    from marimapper.ui.ui_style import LOGO_FILE, logo_url

    assert LOGO_FILE.is_file()
    assert logo_url().startswith("data:image/png;base64,")


def test_one_blue_for_buttons_coloured_or_not():
    """A button given no colour takes the theme's: Load Project and New Project
    sat side by side in two different blues."""
    from marimapper.ui.ui_style import BRAND_COLOR, Color

    assert Color.DEFAULT == palette.BLUE_BUTTON == BRAND_COLOR
