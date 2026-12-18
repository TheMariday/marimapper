"""The LEDs picked out: by a click, by a box on the screen, or by typing."""

from types import SimpleNamespace

import numpy as np
import pytest
import viser.transforms

from marimapper.led import LedMap
from marimapper.ui.selection import Eye, Selection, on_screen
from marimapper.ui.state import MMState

# at the origin looking along +z, +y down the picture, as viser's cameras do
AHEAD = Eye((0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0), np.pi / 2, 2.0)


def picking(*positions, selected="") -> Selection:
    """A selection over a map with an LED at each of these."""
    leds = LedMap.of(dict(enumerate(positions)))
    state = MMState()
    state.selected_leds = selected
    mapping = SimpleNamespace(map_as_shown=lambda: leds)
    return Selection(SimpleNamespace(state=state, mapping=mapping))


def test_the_middle_and_the_edges_of_the_screen():
    """90 degrees up and down, so at a depth of 1 the bottom is at 1; twice as
    wide as it is high, so the right is at 2."""
    points = np.array([[0, 0, 1], [2, 1, 1], [-2, -1, 1]], dtype=float)

    assert on_screen(points, AHEAD) == pytest.approx(
        np.array([[0.5, 0.5], [1, 1], [0, 0]])
    )


def test_where_the_eye_is_and_how_it_is_turned_count():
    """Stood at x=5 and looking back along -x."""
    toward = np.column_stack([[0.0, 1.0, 0.0], [0.0, 0.0, -1.0], [-1.0, 0.0, 0.0]])
    wxyz = tuple(viser.transforms.SO3.from_matrix(toward).wxyz)
    eye = Eye((5.0, 0.0, 0.0), wxyz, np.pi / 2, 1.0)

    assert on_screen(np.array([[4.0, 0.0, 1.0]]), eye) == pytest.approx(
        np.array([[0.5, 0.0]])
    )


def test_an_led_behind_the_eye_is_nowhere_on_the_screen():
    assert np.isnan(on_screen(np.array([[0.0, 0.0, -1.0]]), AHEAD)).all()


def test_a_box_takes_what_is_in_it_however_far_back():
    selection = picking((0, 0, 1), (0, 0, 50), (1.5, 0, 1), (0, 0, -1))

    selection.add_box((0.4, 0.4), (0.6, 0.6), AHEAD)

    assert selection.led_ids() == (0, 1)


def test_a_box_dragged_backwards_is_the_same_box():
    selection = picking((0, 0, 1), (1.5, 0, 1))

    selection.add_box((0.6, 0.6), (0.4, 0.4), AHEAD)

    assert selection.led_ids() == (0,)


def test_a_box_adds_to_what_is_selected():
    selection = picking((0, 0, 1), selected="7-8")

    selection.add_box((0, 0), (1, 1), AHEAD)

    assert selection.led_ids() == (0, 7, 8)


def test_a_box_with_no_map_selects_nothing():
    selection = picking()

    selection.add_box((0, 0), (1, 1), AHEAD)

    assert selection.led_ids() == ()


def test_a_click_adds_an_led_and_another_takes_it_out():
    selection = picking(selected="0-4")

    selection.toggle(9)
    assert selection.led_ids() == (0, 1, 2, 3, 4, 9)
    selection.toggle(2)
    assert selection.led_ids() == (0, 1, 3, 4, 9)


def test_clear_selects_nothing():
    selection = picking(selected="0-4")

    selection.clear()

    assert selection.led_ids() == ()


def test_a_range_half_typed_selects_nothing_rather_than_failing():
    assert picking(selected="0-").led_ids() == ()
