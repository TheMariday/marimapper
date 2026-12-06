import numpy as np

from marimapper import palette
from marimapper.led import (
    LEDInfo,
    LedMap,
    View,
    add_normals,
    fill_gaps,
    get_color,
    merge_duplicates,
    rescale,
)


def test_an_led_placed_twice_keeps_the_copy_seen_from_more_views():
    ids, positions, errors, kinds, seen_from = merge_duplicates(
        [0, 1, 0],
        [(9, 0, 0), (5, 0, 0), (0, 0, 0)],
        [0.1, 0.5, 2.0],
        [(0, 1), (0,), (2, 3, 4)],
    )

    assert list(ids) == [0, 1]
    assert list(positions[0]) == [0, 0, 0], "not averaged towards the outlier"
    assert errors[0] == 2.0, "the kept copy's error"
    assert [LEDInfo(k) for k in kinds] == [LEDInfo.MERGED, LEDInfo.RECONSTRUCTED]
    assert sorted(seen_from[0]) == [0, 1, 2, 3, 4], "every view that saw it"
    assert seen_from[1] == (0,)


def test_copies_seen_from_as_many_views_keep_the_lower_error():
    ids, positions, errors, kinds, seen_from = merge_duplicates(
        [3, 3],
        [(1, 0, 0), (0, 0, 0)],
        [2.0, 1.0],
        [(0,), (1,)],
    )

    assert list(positions[0]) == [0, 0, 0]
    assert errors[0] == 1.0


def test_nothing_to_merge_is_nothing():
    ids, positions, errors, kinds, seen_from = merge_duplicates([], [], [], [])

    assert len(ids) == 0 and len(positions) == 0 and seen_from == ()


def test_gaps_are_judged_by_how_far_apart_the_leds_nearby_are():
    """Two strips, one with LEDs four times closer: each gap fits its own."""
    sparse = {i: (float(i), 0.0, 0.0) for i in range(0, 20) if i != 10}
    dense = {i: (100 + 0.25 * i, 0.0, 0.0) for i in range(100, 200) if i != 150}
    led_map = rescale(LedMap.of(sparse | dense))

    filled = fill_gaps(led_map)

    assert {10, 150} <= set(filled.ids), "both gaps filled"
    assert filled.info()[150] == LEDInfo.INTERPOLATED


def test_a_dense_gap_as_wide_as_the_sparse_strip_is_left():
    """One LED missing on a dense strip, its ends a sparse step per LED
    apart: right for the map as a whole, four times too far for its strip."""
    sparse = {i: (float(i), 0.0, 0.0) for i in range(0, 100)}
    dense = {i: (200 + 0.25 * i, 0.0, 0.0) for i in range(200, 220)}
    dense |= {i: (200 + 0.25 * i + 1.5, 0.0, 0.0) for i in range(221, 240)}
    led_map = rescale(LedMap.of(sparse | dense))

    filled = fill_gaps(led_map)

    assert 220 not in set(filled.ids)


def test_a_gap_is_filled_evenly_between_its_ends():
    led_map = fill_gaps(LedMap.of({0: (0, 0, 0), 6: (6, 0, 0)}))

    assert list(led_map.ids) == list(range(7))
    assert list(led_map.positions[:, 0]) == list(range(7))
    assert [led_map.info()[i] for i in (0, 3, 6)] == [
        LEDInfo.RECONSTRUCTED,
        LEDInfo.INTERPOLATED,
        LEDInfo.RECONSTRUCTED,
    ]


def test_a_gap_whose_ends_are_too_far_apart_is_left():
    led_map = fill_gaps(LedMap.of({0: (0, 0, 0), 2: (9, 0, 0)}))

    assert list(led_map.ids) == [0, 2]


def test_a_gap_longer_than_allowed_is_left():
    led_map = fill_gaps(LedMap.of({0: (0, 0, 0), 9: (9, 0, 0)}), max_missing=5)

    assert list(led_map.ids) == [0, 9]


def test_a_filled_led_was_seen_from_where_its_ends_were():
    led_map = fill_gaps(
        LedMap.of({0: (0, 0, 0), 2: (2, 0, 0)}, seen_from={0: (3,), 2: (4,)})
    )

    assert led_map.seen_from[1] == (3, 4)


def test_a_normal_points_at_the_cameras_that_saw_it():
    cameras = [View(0, np.array([0.0, 0.0, 10.0])), View(1, np.array([0.0, 10.0, 0.0]))]
    led_map = add_normals(
        LedMap.of({0: (0, 0, 0), 1: (0, 0, 0)}, cameras, seen_from={0: (0,), 1: (0, 1)})
    )

    assert np.allclose(led_map.normals[0], [0, 0, 1])
    assert np.allclose(led_map.normals[1], np.array([0, 1, 1]) / np.sqrt(2))


def test_each_kind_is_drawn_in_its_colour():
    led_map = LedMap.of(
        {0: (0, 0, 0), 1: (1, 0, 0), 2: (2, 0, 0)},
        kinds={1: LEDInfo.INTERPOLATED, 2: LEDInfo.MERGED},
    )

    assert [tuple(c) for c in led_map.colors()] == [
        palette.GREEN,
        palette.BLUE,
        palette.BLUE,
    ]
    assert get_color(LEDInfo.NONE) == palette.GREY


def test_merged_and_gap_filled_leds_look_alike():
    """Both blue: neither is a clean reconstruction."""
    assert get_color(LEDInfo.INTERPOLATED) == get_color(LEDInfo.MERGED)


def test_a_map_counts_its_kinds():
    led_map = LedMap.of(
        {0: (0, 0, 0), 1: (1, 0, 0), 2: (2, 0, 0)}, kinds={1: LEDInfo.INTERPOLATED}
    )

    assert led_map.count(LEDInfo.INTERPOLATED) == 1
    assert led_map.count(LEDInfo.RECONSTRUCTED) == 2
    assert len(LedMap.empty()) == 0
