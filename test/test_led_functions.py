import numpy as np

from marimapper import palette
import pytest

from marimapper.led import (
    CURVED,
    MAX_STRIP_DISTANCE,
    LEDInfo,
    LedMap,
    View,
    add_orientations,
    facing,
    fill_gaps,
    get_color,
    merge_duplicates,
    rescale,
    strip_directions,
    strip_pairs,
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
    led_map = add_orientations(
        LedMap.of({0: (0, 0, 0), 1: (0, 0, 0)}, cameras, seen_from={0: (0,), 1: (0, 1)})
    )

    assert np.allclose(led_map.normals[0], [0, 0, 1])
    assert np.allclose(led_map.normals[1], np.array([0, 1, 1]) / np.sqrt(2))


def a_strip(*positions, seen_by=None, ids=None):
    """LEDs 0, 1, 2... at these positions, all seen by the cameras given."""
    ids = ids or range(len(positions))
    cameras = [View(i, np.array(at, dtype=float)) for i, at in enumerate(seen_by or ())]
    views = tuple(range(len(cameras)))
    return LedMap.of(
        dict(zip(ids, positions, strict=True)),
        cameras,
        seen_from={led_id: views for led_id in ids},
    )


def test_a_strip_runs_from_the_led_before_to_the_one_after():
    """Across a bend, the middle LED follows the chord past it."""
    along = strip_directions(a_strip((0, 0, 0), (1, 0, 0), (1, 1, 0)))

    assert np.allclose(along[1], np.array([1, 1, 0]) / np.sqrt(2))


def test_a_strip_s_ends_follow_their_one_neighbour_up_the_strip():
    along = strip_directions(a_strip((0, 0, 0), (1, 0, 0), (2, 0, 0)))

    assert np.allclose(along, [[1, 0, 0]] * 3), "towards the next LED up"


def test_an_led_with_no_strip_either_side_has_no_direction():
    """A gap in ids, or a jump across the model, is not a run of strip."""
    gap = strip_directions(a_strip((0, 0, 0), (1, 0, 0), ids=[0, 5]))
    jump = strip_directions(a_strip((0, 0, 0), (MAX_STRIP_DISTANCE + 0.1, 0, 0)))

    assert np.allclose(gap, 0)
    assert np.allclose(jump, 0)


def test_a_normal_is_square_to_its_strip_turned_towards_the_cameras():
    """A camera off to one side along the strip turns it no further than square."""
    led_map = add_orientations(
        a_strip((0, 0, 0), (1, 0, 0), (2, 0, 0), seen_by=[(10.0, 0.0, 5.0)])
    )

    assert np.allclose(led_map.normals, [[0, 0, 1]] * 3)


def test_a_normal_leans_round_the_strip_towards_the_cameras():
    led_map = add_orientations(a_strip((0, 0, 0), (1, 0, 0), seen_by=[(3.0, 4.0, 4.0)]))

    # (3, 4, 4) and (2, 4, 4) from each, less the part along the strip
    assert np.allclose(led_map.normals, [np.array([0, 1, 1]) / np.sqrt(2)] * 2)


def test_an_led_off_any_strip_faces_the_cameras():
    led_map = add_orientations(a_strip((0, 0, 0), seen_by=[(3.0, 0.0, 4.0)]))

    assert np.allclose(led_map.normals[0], [0.6, 0, 0.8])


def test_an_led_seen_from_straight_along_its_strip_faces_the_cameras():
    """No side of the strip is nearer the camera: there is nothing to square to."""
    led_map = add_orientations(
        a_strip((0, 0, 0), (1, 0, 0), seen_by=[(10.0, 0.0, 0.0)])
    )

    assert np.allclose(led_map.normals, [[1, 0, 0]] * 2)


def angles_between_neighbours(led_map) -> np.ndarray:
    cosines = (led_map.normals[:-1] * led_map.normals[1:]).sum(axis=1)
    return np.degrees(np.arccos(np.clip(cosines, -1, 1)))


def a_jittered_strip(way, seen_by):
    """Thirty LEDs from the origin, this way."""
    jitter = np.random.default_rng(1).normal(0, 0.02, (30, 3))
    line = np.arange(30)[:, None] * np.array(way, dtype=float)
    return a_strip(*(line + jitter), seen_by=seen_by)


@pytest.mark.parametrize("way", [(1, 0, 0), (0, 1, 0), (0, 0, 1)], ids="xyz")
def test_an_led_seen_from_nearly_along_its_strip_faces_the_cameras(way):
    """Which side of the strip they were on came down to the jitter: normals
    pointed every way round it, 105 degrees from one LED to the next."""
    camera = 60.0 * np.array(way)
    led_map = add_orientations(a_jittered_strip(way, [camera]))

    assert max(angles_between_neighbours(led_map)) < 1
    assert np.allclose(led_map.normals, way, atol=0.01)
    # nor does it roll from one to the next
    assert np.allclose(led_map.orientations, led_map.orientations[0], atol=0.01)


def test_a_strip_seen_from_all_round_does_not_face_every_way():
    """The cameras average out on its axis: the same as seeing it end on."""
    turns = np.linspace(0, 2 * np.pi, 8, endpoint=False)
    ring = [(20 * np.cos(turn), 15.0, 20 * np.sin(turn)) for turn in turns]

    led_map = add_orientations(a_jittered_strip((0, 1, 0), ring))

    assert np.median(angles_between_neighbours(led_map)) < 1


def test_a_strip_seen_at_a_slant_is_still_squared_to():
    """Ten degrees off end on is enough to say which side the camera is."""
    led_map = add_orientations(
        a_strip((0, 0, 0), (1, 0, 0), seen_by=[(100.0, 0.0, 18.0)])
    )

    assert np.allclose(led_map.normals, [[0, 0, 1]] * 2)


def test_each_led_lies_along_its_strip_towards_the_next_one_up():
    led_map = add_orientations(
        a_strip((0, 0, 0), (0, 1, 0), (0, 2, 0), seen_by=[(0.0, 1.0, 10.0)])
    )

    for orientation in led_map.orientations:
        along, across, normal = orientation.T
        assert np.allclose(along, [0, 1, 0])
        assert np.allclose(normal, [0, 0, 1])
        assert np.allclose(across, np.cross(normal, along))


def a_filled_gap(before_faces, after_faces, missing=3):
    """LED 0 and LED missing + 1 along x, seen by cameras far off each way they
    face, with the gap between filled as fill_gaps does."""
    last = missing + 1
    far = 1e4
    cameras = [
        View(0, np.array([0.0, 0.0, 0.0]) + far * np.array(before_faces)),
        View(1, np.array([float(last), 0.0, 0.0]) + far * np.array(after_faces)),
    ]
    ids = range(last + 1)
    return LedMap.of(
        {i: (float(i), 0.0, 0.0) for i in ids},
        cameras,
        seen_from={i: (0,) if i == 0 else (1,) if i == last else (0, 1) for i in ids},
        kinds={i: LEDInfo.INTERPOLATED for i in range(1, last)},
    )


def test_a_gap_filled_led_is_turned_part_way_as_it_is_placed():
    """A quarter of the way along the gap, a quarter of the way round: not the
    cameras' average, which would turn every one of them half way."""
    led_map = add_orientations(a_filled_gap((0, 0, 1), (0, 1, 0)))

    for led_id, share in ((1, 0.25), (2, 0.5), (3, 0.75)):
        angle = np.pi / 2 * share
        assert np.allclose(led_map.normals[led_id], [0, np.sin(angle), np.cos(angle)])
        assert np.allclose(led_map.orientations[led_id][:, 0], [1, 0, 0])


def test_a_gap_s_ends_keep_their_own_way():
    led_map = add_orientations(a_filled_gap((0, 0, 1), (0, 1, 0)))

    assert np.allclose(led_map.normals[0], [0, 0, 1])
    assert np.allclose(led_map.normals[4], [0, 1, 0])


def test_a_gap_with_an_end_not_worked_out_is_left_as_its_cameras_have_it():
    gap = a_filled_gap((0, 0, 1), (0, 1, 0))
    gap = gap.changed(seen_from=((),) + gap.seen_from[1:])  # LED 0: no cameras

    led_map = add_orientations(gap)

    assert not led_map.orientations[0].any()
    assert np.allclose(led_map.normals[2], np.array([0, 1, 1]) / np.sqrt(2))


def test_every_orientation_is_a_turn():
    """Not a stretch or a mirror, gap-filled or not."""
    led_map = add_orientations(a_filled_gap((0, 0.6, 0.8), (0, -1, 0.1)))

    for orientation in led_map.orientations:
        assert np.allclose(orientation.T @ orientation, np.eye(3))
        assert np.isclose(np.linalg.det(orientation), 1.0)


def test_an_led_given_only_a_normal_lies_along_the_map_s_x():
    along, _, normal = facing((0, 0, 2)).T

    assert np.allclose(normal, [0, 0, 1]), "made unit"
    assert np.allclose(along, [1, 0, 0])


def test_an_led_facing_along_x_lies_along_z():
    along, _, _ = facing((1, 0, 0)).T

    assert np.allclose(along, [0, 0, 1])


def test_an_led_with_no_normal_has_no_orientation():
    assert not facing((0, 0, 0)).any()


def round_a_circle(ids, radius=3.0):
    """LEDs 1 apart round a circle, by id: a strip wrapped round a post."""
    step = 2 * np.arcsin(0.5 / radius)
    return {i: (radius * np.cos(i * step), radius * np.sin(i * step), 0.0) for i in ids}


def filled_positions(led_map) -> dict:
    return {
        int(led_id): position
        for led_id, position, kind in zip(
            led_map.ids, led_map.positions, led_map.kinds, strict=True
        )
        if kind == LEDInfo.INTERPOLATED.value
    }


def test_a_curved_fill_follows_a_bend_a_straight_one_cuts_across():
    truth = round_a_circle(range(10))
    seen = {i: p for i, p in truth.items() if i not in (4, 5, 6)}

    straight = filled_positions(fill_gaps(LedMap.of(seen)))
    curved = filled_positions(fill_gaps(LedMap.of(seen), shape=CURVED))

    assert sorted(curved) == sorted(straight) == [4, 5, 6]
    off = {i: np.linalg.norm(curved[i] - truth[i]) for i in curved}
    assert max(off.values()) < 0.05, off
    assert np.linalg.norm(straight[5] - truth[5]) > 0.5, "the chord sags inside"


def a_sparser_strip(spacing, missing=(1004, 1005, 1006)):
    """A long straight strip 1 apart, and another round a post this much
    sparser: where the post's LEDs are, and the map without the missing."""
    truth = {
        1000 + i: spacing * np.array(p) for i, p in round_a_circle(range(16)).items()
    }
    seen = {i: (float(i), 50.0, 0.0) for i in range(100)}
    seen.update({i: p for i, p in truth.items() if i not in missing})
    return truth, LedMap.of(seen)


@pytest.mark.parametrize("spacing", [1.6, 2.0, 4.0])
def test_a_curved_fill_follows_a_strip_sparser_than_the_rest(spacing):
    """Its steps are all jumps by the map's spacing, so it had no direction to
    follow, and was filled straight."""
    truth, led_map = a_sparser_strip(spacing)

    curved = filled_positions(fill_gaps(led_map, shape=CURVED))

    assert sorted(curved) == [1004, 1005, 1006]
    off = {i: np.linalg.norm(curved[i] - truth[i]) / spacing for i in curved}
    assert max(off.values()) < 0.05, off


def test_a_jump_on_a_sparser_strip_is_still_a_jump():
    """Two of its own spacings is no run of strip, any more than on the rest."""
    seen = {i: (float(i), 50.0, 0.0) for i in range(100)}
    seen.update({1000 + i: (2.0 * i + 2.0 * (i > 7), 0.0, 0.0) for i in range(16)})
    led_map = LedMap.of(seen)

    joined = led_map.ids[strip_pairs(led_map)]

    assert 1006 in joined and 1008 in joined
    assert 1007 not in joined


@pytest.mark.parametrize("off_by", [1.0, 1.5, 3.0])
def test_badly_placed_leds_are_not_a_sparser_strip(off_by):
    """Their steps are long too, but any length: joined up, they were drawn as
    a zigzag, and a curved fill followed it."""
    positions = np.array([(float(i), 0.0, 0.0) for i in range(300)])
    noise = np.random.default_rng(3).normal(0, off_by, (60, 3))
    positions[120:180] += noise
    led_map = LedMap.of(dict(enumerate(positions)))
    steps = np.linalg.norm(np.diff(positions, axis=0), axis=1)

    assert strip_pairs(led_map).tolist() == (
        np.flatnonzero(steps < MAX_STRIP_DISTANCE).tolist()
    )


def test_a_sparser_strip_is_followed_to_where_a_denser_one_starts():
    """Numbered straight on from it: half the steps about its end are short."""
    positions = [(4.0 * i, 0.0, 0.0) for i in range(40)]
    positions += [(4.0 * 39, 20.0 + i, 0.0) for i in range(200)]
    led_map = LedMap.of(dict(enumerate(positions)))

    joined = strip_pairs(led_map).tolist()

    assert joined == [row for row in range(239) if row != 39]


def test_jumps_as_long_as_each_other_are_still_jumps():
    """Pairs of LEDs 4 apart: every other step is long, and all those alike."""
    positions = [(4.0 * (i // 2) + i % 2, 0.0, 0.0) for i in range(80)]
    led_map = LedMap.of(dict(enumerate(positions)))

    assert strip_pairs(led_map).tolist() == list(range(0, 80, 2))


def test_a_curved_fill_spaces_its_leds_evenly_along_the_curve():
    seen = {i: p for i, p in round_a_circle(range(10)).items() if i not in (4, 5, 6)}

    led_map = fill_gaps(LedMap.of(seen), shape=CURVED)

    run = led_map.positions[3:8]
    steps = np.linalg.norm(np.diff(run, axis=0), axis=1)
    assert np.ptp(steps) < 0.01, steps


def test_a_curved_fill_is_as_long_as_the_strip_should_be():
    """Three LEDs missing: four spacings of strip between the gap's ends."""
    seen = {i: p for i, p in round_a_circle(range(10)).items() if i not in (4, 5, 6)}

    led_map = fill_gaps(LedMap.of(seen), shape=CURVED)

    run = led_map.positions[3:8]
    assert np.linalg.norm(np.diff(run, axis=0), axis=1).sum() == pytest.approx(
        4.0, rel=0.01
    )


def test_a_gap_already_as_long_as_the_strip_still_follows_it():
    """No slack to take up, so the curve isn't sized to the strip's length,
    but it still leaves and arrives the way the strip does: here the strip
    steps 0.1 up after the gap, leaving it 12 degrees off the chord."""
    seen = {i: (float(i), 0.1 * (i > 5), 0.0) for i in range(10) if i not in (4, 5)}
    seen[6] = (6.2, 0.0, 0.0)  # a touch further than three spacings on

    straight = filled_positions(fill_gaps(LedMap.of(seen)))
    curved = filled_positions(fill_gaps(LedMap.of(seen), shape=CURVED))

    assert sorted(curved) == [4, 5]
    for led_id in curved:
        off = curved[led_id] - straight[led_id]
        assert off[1] < -0.02, "dips below the chord, into the step's S"
        assert np.linalg.norm(off) < 0.15


def test_a_corner_wider_than_the_strip_s_spacing_still_curves():
    """Round a panel's corner the wire runs longer between pixels, so the
    chord is longer than the spacing says the strip is: its length can't size
    the curve, but the turn still can. A square corner at (5.8, 0): ids 0-4
    along x, 6-10 up y, 1 apart, and LED 5 missing round it."""
    seen = {i: (float(i), 0.0, 0.0) for i in range(5)}
    seen.update({i: (5.8, 1.2 + (i - 6), 0.0) for i in range(6, 11)})
    corner = np.array([5.8, 0.0, 0.0])
    middle = (np.array(seen[4]) + np.array(seen[6])) / 2
    assert np.linalg.norm(np.subtract(seen[6], seen[4])) > 2, "wider than 2 spacings"

    straight = filled_positions(fill_gaps(LedMap.of(seen)))
    curved = filled_positions(fill_gaps(LedMap.of(seen), shape=CURVED))

    assert sorted(curved) == sorted(straight) == [5]
    assert np.allclose(straight[5], middle)
    # bowed out from the chord towards the corner, as the strip went
    out = (corner - middle) / np.linalg.norm(corner - middle)
    assert np.dot(curved[5] - middle, out) > 0.3


def test_a_strip_running_straight_through_a_gap_is_not_bent_to_take_up_slack():
    """Jitter makes a straight strip's spacing look a touch long; a curve
    sized to take that up would bulge out of line. It follows the strip's
    few degrees either side instead."""
    # either side a few degrees off the gap's line, both towards the same
    # side of it as jitter can leave them, and a little short across it
    seen = {i: (float(i), -0.12 * (3 - i), 0.0) for i in range(4)}  # 7 degrees
    seen.update({i: (i - 0.05, -0.12 * (i - 6), 0.0) for i in range(6, 10)})

    straight = filled_positions(fill_gaps(LedMap.of(seen)))
    curved = filled_positions(fill_gaps(LedMap.of(seen), shape=CURVED))

    assert sorted(curved) == [4, 5]
    for led_id in curved:
        assert 0 < curved[led_id][1] - straight[led_id][1] < 0.1


def test_a_curved_fill_of_a_straight_strip_is_straight():
    seen = {i: (float(i), 0.0, 0.0) for i in range(10) if i not in (4, 5, 6)}

    straight = filled_positions(fill_gaps(LedMap.of(seen)))
    curved = filled_positions(fill_gaps(LedMap.of(seen), shape=CURVED))

    for led_id in straight:
        assert np.allclose(curved[led_id], straight[led_id])


def test_a_gap_with_nothing_either_side_is_filled_straight_either_way():
    """No strip outside it to follow: the curve has only the chord to go by."""
    seen = {0: (0.0, 0.0, 0.0), 4: (4.0, 0.0, 0.0)}

    straight = filled_positions(fill_gaps(LedMap.of(seen)))
    curved = filled_positions(fill_gaps(LedMap.of(seen), shape=CURVED))

    for led_id in straight:
        assert np.allclose(curved[led_id], straight[led_id])


def test_a_gap_shape_nobody_offers_is_refused():
    seen = {0: (0.0, 0.0, 0.0), 2: (2.0, 0.0, 0.0)}

    with pytest.raises(ValueError, match="no gap shape"):
        fill_gaps(LedMap.of(seen), shape="wiggly")


def test_each_kind_is_drawn_in_its_colour():
    led_map = LedMap.of(
        {0: (0, 0, 0), 1: (1, 0, 0), 2: (2, 0, 0)},
        kinds={1: LEDInfo.INTERPOLATED, 2: LEDInfo.MERGED},
    )

    assert [tuple(c) for c in led_map.colors()] == [
        palette.GREEN,
        palette.BLUE,
        palette.RED,
    ]
    assert get_color(LEDInfo.NONE) == palette.GREY


def test_merged_and_gap_filled_leds_look_different():
    """Gap filled is blue; merged, placed twice from cameras that disagreed, red."""
    assert get_color(LEDInfo.INTERPOLATED) == palette.BLUE
    assert get_color(LEDInfo.MERGED) == palette.RED


def test_a_map_counts_its_kinds():
    led_map = LedMap.of(
        {0: (0, 0, 0), 1: (1, 0, 0), 2: (2, 0, 0)}, kinds={1: LEDInfo.INTERPOLATED}
    )

    assert led_map.count(LEDInfo.INTERPOLATED) == 1
    assert led_map.count(LEDInfo.RECONSTRUCTED) == 2
    assert len(LedMap.empty()) == 0
