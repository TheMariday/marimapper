"""Where somebody has put the map, and what that means on the way out.

The handle moves what is drawn. These are about the two places that has to
follow it: the project file, and an export.
"""

import numpy as np
import pytest

from marimapper.led import LEDInfo, LedMap
from marimapper.ui import transform
from marimapper.ui.transform import Transform

# a quarter turn about +y, which viser writes wxyz
QUARTER_TURN_Y = (0.7071067811865476, 0.0, 0.7071067811865476, 0.0)


def an_led(led_id=0, position=(1.0, 0.0, 0.0), normal=(0.0, 1.0, 0.0), **more):
    """A map of one LED."""
    return LedMap.of({led_id: position}, normals={led_id: normal}, **more)


def test_a_map_nobody_has_moved_is_the_identity():
    assert Transform().is_identity()


def test_moving_it_at_all_is_not():
    assert not Transform(position=(0.0, 0.1, 0.0)).is_identity()
    assert not Transform(wxyz=QUARTER_TURN_Y).is_identity()


def test_what_viser_hands_over_settles_into_plain_numbers():
    """A handle gives numpy arrays, which do not compare or save like state."""
    moved = Transform(np.array([1.0, 2.0, 3.0]), np.array([1.0, 0.0, 0.0, 0.0]))

    assert moved.position == (1.0, 2.0, 3.0)
    assert moved == Transform(position=(1, 2, 3))


def test_a_saved_transform_comes_back_the_same():
    """JSON has no tuples, so it returns as lists and must still compare."""
    saved = Transform(position=(1.0, 2.0, 3.0), wxyz=QUARTER_TURN_Y)

    assert Transform(position=[1.0, 2.0, 3.0], wxyz=list(QUARTER_TURN_Y)) == saved


def test_a_transform_that_is_not_one_says_so():
    with pytest.raises(ValueError, match="position"):
        Transform(position=(1.0, 2.0))
    with pytest.raises(ValueError, match="wxyz"):
        Transform(wxyz="nowhere")


# ----------------------------------------------------- applying it to a map


def test_an_unmoved_map_is_handed_back_untouched():
    led_map = an_led()

    assert transform.applied(led_map, Transform()) is led_map


def test_moving_the_map_moves_the_leds():
    moved = transform.applied(an_led(position=(1.0, 2.0, 3.0)), Transform((10, 0, 0)))

    assert np.allclose(moved.positions[0], [11.0, 2.0, 3.0])


def test_turning_the_map_turns_the_leds():
    moved = transform.applied(
        an_led(position=(1.0, 0.0, 0.0)), Transform(wxyz=QUARTER_TURN_Y)
    )

    # a quarter turn about +y takes +x to -z
    assert np.allclose(moved.positions[0], [0.0, 0.0, -1.0], atol=1e-6)


def test_a_normal_is_turned_but_not_carried():
    """It points somewhere; it is not somewhere."""
    moved = transform.applied(
        an_led(normal=(1.0, 0.0, 0.0)), Transform((10.0, 20.0, 30.0), QUARTER_TURN_Y)
    )

    assert np.allclose(moved.normals[0], [0.0, 0.0, -1.0], atol=1e-6)


def test_the_map_on_screen_is_left_alone():
    """An export must not quietly move the reconstruction it came from."""
    led_map = an_led(position=(1.0, 2.0, 3.0))

    transform.applied(led_map, Transform((10.0, 10.0, 10.0)))

    assert np.allclose(led_map.positions[0], [1.0, 2.0, 3.0])


def test_what_an_led_is_keeps_coming_along():
    led_map = an_led(led_id=4, kinds={4: LEDInfo.INTERPOLATED})

    moved = transform.applied(led_map, Transform((1.0, 0.0, 0.0)))

    assert moved.info() == {4: LEDInfo.INTERPOLATED}
