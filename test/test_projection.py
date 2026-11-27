"""The map flattened to 2D along an axis."""

import numpy as np

from marimapper.projection import ALONG_X, ALONG_Y, ALONG_Z, along_axis, normalised

# a point to the right (+x), up (+y) and towards the viewer (+z)
RIGHT_UP_NEAR = [[1.0, 2.0, 3.0]]


def test_along_y_drops_height_and_puts_the_near_side_at_the_bottom():
    assert along_axis(RIGHT_UP_NEAR, ALONG_Y).tolist() == [[1.0, 3.0]]


def test_along_z_drops_depth_and_puts_up_at_the_top():
    # v runs down the picture, as a scan's does
    assert along_axis(RIGHT_UP_NEAR, ALONG_Z).tolist() == [[1.0, -2.0]]


def test_along_x_is_seen_from_the_right():
    # looking along -x, the near side (+z) is on the left
    assert along_axis(RIGHT_UP_NEAR, ALONG_X).tolist() == [[-3.0, -2.0]]


def test_normalised_keeps_the_shape_and_centres_the_short_side():
    uv = normalised([[0.0, 0.0], [4.0, 2.0]])

    # 4 wide, 2 tall: u spans 0 to 1, v half of that, centred
    assert uv.tolist() == [[0.0, 0.25], [1.0, 0.75]]


def test_a_single_point_lands_in_the_middle():
    assert normalised([[3.0, 7.0]]).tolist() == [[0.5, 0.5]]


def test_nothing_normalised_is_nothing():
    assert len(normalised(np.empty((0, 2)))) == 0
