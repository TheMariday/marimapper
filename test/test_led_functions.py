import numpy as np

from marimapper import curves, palette
import pytest

from marimapper.led import (
    CURVED,
    GAP_SHAPES,
    MAX_STRIP_DISTANCE,
    LEDInfo,
    LedMap,
    View,
    facing,
    fill_gaps,
    get_color,
    merge_duplicates,
    rescale,
)
from marimapper.orientation import add_orientations, strip_directions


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


def test_an_led_lies_along_what_it_is_given_as_a_plain_tuple():
    along, _, normal = facing((0, 0, 1), (0, 1, 0)).T

    assert np.allclose(along, [0, 1, 0])
    assert np.allclose(normal, [0, 0, 1])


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
    """Its steps are all jumps by the map's spacing: judged by that it had no
    direction to follow, and was filled straight."""
    truth, led_map = a_sparser_strip(spacing)

    curved = filled_positions(fill_gaps(led_map, shape=CURVED))

    assert sorted(curved) == [1004, 1005, 1006]
    off = {i: np.linalg.norm(curved[i] - truth[i]) / spacing for i in curved}
    assert max(off.values()) < 0.05, off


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
    """However little slack there is, it leaves and arrives the way the strip
    does: here the strip steps 0.1 up after the gap."""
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
    chord is longer than the spacing says the strip is. A square corner at
    (5.8, 0): ids 0-4 along x, 6-10 up y, 1 apart, and LED 5 missing round it."""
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


def test_a_strip_running_nearly_straight_through_a_gap_hardly_bends():
    """Jitter leaves a straight strip a few degrees off either side of a gap:
    the curve follows those, and bulges no further out of line."""
    # either side a few degrees off the gap's line, both towards the same
    # side of it as jitter can leave them, and a little short across it
    seen = {i: (float(i), -0.12 * (3 - i), 0.0) for i in range(4)}  # 7 degrees
    seen.update({i: (i - 0.05, -0.12 * (i - 6), 0.0) for i in range(6, 10)})

    straight = filled_positions(fill_gaps(LedMap.of(seen)))
    curved = filled_positions(fill_gaps(LedMap.of(seen), shape=CURVED))

    assert sorted(curved) == [4, 5]
    for led_id in curved:
        assert 0 < curved[led_id][1] - straight[led_id][1] < 0.1


def a_hairpin(missing=5, apart=1.5):
    """A strip out along y=0 and back along y=apart, 1 between LEDs, turning
    round past x=0 where `missing` LEDs weren't found: its ends only `apart`
    from each other, though the strip between them is missing + 1 long."""
    out = {i: (-5.0 + i, 0.0, 0.0) for i in range(6)}
    back = {6 + missing + i: (-i, apart, 0.0) for i in range(6)}
    return {**out, **back}


def test_a_curved_fill_round_a_hairpin_spaces_its_leds_as_the_strip_does():
    """A circular arc through the turn is half the strip's length: its five
    LEDs came out bunched, a third of the strip's spacing apart, and too
    close to be filled at all."""
    led_map = fill_gaps(LedMap.of(a_hairpin()), shape=CURVED)

    run = led_map.positions[5:12]
    steps = np.linalg.norm(np.diff(run, axis=0), axis=1)
    assert steps.min() > 0.9, steps
    assert steps.max() < 1.1, steps
    assert (run[1:-1, 0] > 0).all(), "the loop bows out past the ends"


def test_a_gap_round_a_hairpin_is_filled_curved_at_the_default_spacing_error():
    """A strip turning round a half circle: its ends are 0.64 of the strip
    apart per LED, far short of the spacing straight, but the arc through the
    turn is the strip's length."""
    seen = LedMap.of(a_hairpin(apart=12 / np.pi))  # half round: 6 long

    assert not filled_positions(fill_gaps(seen))
    assert len(filled_positions(fill_gaps(seen, shape=CURVED))) == 5


def test_a_curve_longer_than_the_strip_is_shortened_to_it():
    """Round a wide hairpin the arc through the turn is 3.5 long where the
    strip across its two missing LEDs is 3: they came out 1.15 apart."""
    led_map = fill_gaps(LedMap.of(a_hairpin(missing=2, apart=2.2)), shape=CURVED)

    run = led_map.positions[5:9]
    steps = np.linalg.norm(np.diff(run, axis=0), axis=1)
    assert len(filled_positions(led_map)) == 2
    assert (abs(steps - 1) < 0.05).all(), steps
    assert (run[1:-1, 0] > 0.3).all(), "still bowed round the turn"


def test_a_curve_that_cannot_stretch_to_the_strip_is_refused():
    """Either end turned 12 degrees off a gap whose ends are half as far
    apart as the strip: stretched any further its curve would fold back on
    itself, and its LEDs, half the spacing apart, are too close."""
    turn = np.radians(12)
    along = np.array([np.cos(turn), np.sin(turn), 0.0])
    away = np.array([np.cos(turn), -np.sin(turn), 0.0])
    seen = {i: tuple(-(4 - i) * along) for i in range(5)}  # ends at the origin
    seen.update({i: tuple([2.0, 0, 0] + (i - 8) * away) for i in range(8, 13)})

    assert not filled_positions(fill_gaps(LedMap.of(seen), shape=CURVED))
    assert filled_positions(fill_gaps(LedMap.of(seen), min_distance=0.1, shape=CURVED))


def test_a_straight_strip_s_ends_too_close_are_refused_either_way():
    """No curve is drawn round a straight strip, so its LEDs stay bunched on
    the line between its ends, too close to fill."""
    seen = {i: (float(i), 0.0, 0.0) for i in range(5)}
    seen.update({i: (i - 2.0, 0.0, 0.0) for i in range(8, 13)})  # 3 missing, 2 apart

    assert not filled_positions(fill_gaps(LedMap.of(seen), shape=CURVED))


def test_a_straight_strip_with_its_ends_too_close_is_not_folded_back():
    """A straight strip has nothing to say which way it would bow: its LEDs
    stay on the line between its ends, bunched or not."""
    seen = {i: (float(i), 0.0, 0.0) for i in range(5)}
    seen.update({i: (i - 2.0, 0.0, 0.0) for i in range(8, 13)})  # 3 missing, 2 apart

    led_map = fill_gaps(LedMap.of(seen), min_distance=0.1, shape=CURVED)

    filled = np.array(list(filled_positions(led_map).values()))
    assert len(filled) == 3
    assert np.allclose(filled[:, 1:], 0)
    assert ((filled[:, 0] > 4) & (filled[:, 0] < 6)).all()


@pytest.mark.parametrize("bow", [-1, 1], ids=["S", "C"])
def test_a_nearly_straight_strip_s_fill_never_folds_back(bow):
    """Jitter turned its ends 12 degrees, past what counts as straight, and
    stretching the curve to the strip's length folded it into a loop with
    all three LEDs bunched in the middle of the gap."""
    from marimapper.curves import curve_between

    turn = np.radians(12)
    start, end = np.zeros(3), np.array([2.0, 0.0, 0.0])
    from_start = np.array([np.cos(turn), np.sin(turn), 0.0])
    from_end = np.array([-np.cos(turn), bow * np.sin(turn), 0.0])

    filled = curve_between(start, end, from_start, from_end, np.arange(1, 4) / 4, 4.0)

    along = np.concatenate([[0.0], filled[:, 0], [2.0]])
    assert (np.diff(along) > 0.4).all(), along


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


@pytest.mark.parametrize("shape", GAP_SHAPES)
def test_a_jump_nearby_does_not_pass_for_the_strip_s_spacing(shape):
    """With only two pairs nearby, one of them a jump 10 across the model,
    the spacing there would be 5.5: ends 3 of those apart would pass for a
    gap of two. Too few to go by, it is judged by the map's spacing, 1."""
    seen = {i: (float(i), 50.0, 0.0) for i in range(100, 121)}  # the map's 1
    seen.update({0: (0.0, 0.0, 0.0), 1: (1.0, 0.0, 0.0), 2: (11.0, 0.0, 0.0)})
    seen[5] = (11.0 + 3 * 5.5, 0.0, 0.0)

    assert not filled_positions(fill_gaps(LedMap.of(seen), shape=shape))


def a_long_gap_between_close_ends() -> dict:
    """One strip runs along x into the origin and the next leaves 2 above it
    along y: 25 LEDs missing between ends 2 apart."""
    seen = {i: (i - 4.0, 0.0, 0.0) for i in range(5)}
    seen.update({i: (0.0, i - 28.0, 0.0) for i in range(30, 35)})
    return seen


def test_a_curve_is_not_stretched_out_of_the_model(monkeypatch):
    """Handles 26 long would make the length up, out of a model a few LEDs
    across: further than CURVE_MAX_REACH spacings, the gap is refused."""
    led_map = LedMap.of(a_long_gap_between_close_ends())

    assert not filled_positions(fill_gaps(led_map, max_missing=30, shape=CURVED))

    monkeypatch.setattr(curves, "CURVE_MAX_REACH", 1000.0)
    assert filled_positions(fill_gaps(led_map, max_missing=30, shape=CURVED))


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
