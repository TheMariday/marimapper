"""The scans of a project: their detections, their names, and the list itself."""

from marimapper.ui import scans
from marimapper.ui.state import Detection, MMState, Scan


def seen(*uvs) -> list:
    """Detections at these places, numbered from zero."""
    return [Detection(i, u, v) for i, (u, v) in enumerate(uvs)]


def test_view_ids_continue_after_the_last_scan():
    state = MMState()
    assert scans.next_view_id(state) == 0

    state.scans = [Scan(view_id=0), Scan(view_id=1)]
    assert scans.next_view_id(state) == 2


def test_a_deleted_scans_number_comes_free_again():
    """Nothing is left behind to collide with: the row goes, and the app
    drops the detections it was holding under that number."""
    state = MMState()
    state.scans = [Scan(view_id=0), Scan(view_id=1)]

    state.scans = scans.without(state.scans, 1)

    assert scans.next_view_id(state) == 1


def a_state(*detections_per_scan) -> MMState:
    state = MMState()
    state.name = "proj"
    state.scans = [
        Scan(view_id=index, detections=list(detections))
        for index, detections in enumerate(detections_per_scan)
    ]
    return state


def test_a_scan_hands_out_its_detections_as_2d_leds():
    scan = Scan(view_id=7, detections=seen((0.1, 0.2), (0.3, 0.4)))

    leds = scans.detections_for(scan)

    assert [(led.led_id, led.point.u(), led.point.v()) for led in leds] == [
        (0, 0.1, 0.2),
        (1, 0.3, 0.4),
    ]


def test_the_2d_set_is_every_enabled_scan():
    state = a_state(seen((0.1, 0.2), (0.3, 0.4), (0.5, 0.6)), seen((0.7, 0.8)))

    assert len(scans.leds_2d(state)) == 4


def test_a_disabled_scan_is_left_out():
    state = a_state(seen((0.1, 0.2), (0.3, 0.4), (0.5, 0.6)), seen((0.7, 0.8)))
    state.scans[1].enabled = False

    assert len(scans.leds_2d(state)) == 3


def test_a_switched_off_scan_is_left_out():
    state = a_state(seen((0.1, 0.2), (0.3, 0.4), (0.5, 0.6)), seen((0.7, 0.8)))
    state.scans[0].enabled = False

    assert len(scans.leds_2d(state)) == 1


def test_detections_keep_the_view_they_came_from():
    state = a_state(seen((0.1, 0.2)), seen((0.7, 0.8)))

    assert {led.view_id for led in scans.leds_2d(state)} == {0, 1}


def test_changing_one_scan_leaves_the_others_alone():
    original = [Scan(view_id=0), Scan(view_id=1)]

    changed = scans.with_change(original, 1, enabled=False)

    assert [scan.enabled for scan in changed] == [True, False]
    assert original[1].enabled is True, "the original list must not be touched"


def test_removing_a_scan_drops_only_that_one():
    original = [Scan(view_id=0), Scan(view_id=1)]

    assert [s.view_id for s in scans.without(original, 0)] == [1]


# ----------------------------------- how much of the strip a project has seen


def test_a_project_with_no_scans_has_seen_nothing():
    assert scans.led_count(MMState()) == 0


def test_the_count_runs_one_past_the_highest_led_seen():
    state = MMState()
    state.scans = [Scan(view_id=0, detections=[Detection(7, 0.1, 0.1)])]

    assert scans.led_count(state) == 8


def test_the_count_takes_the_highest_across_every_scan():
    state = MMState()
    state.scans = [
        Scan(view_id=0, detections=[Detection(4, 0.1, 0.1)]),
        Scan(view_id=1, detections=[Detection(11, 0.2, 0.2)]),
    ]

    assert scans.led_count(state) == 12


def test_a_switched_off_scan_does_not_count_towards_the_strip():
    state = MMState()
    state.scans = [
        Scan(view_id=0, detections=[Detection(4, 0.1, 0.1)]),
        Scan(view_id=1, enabled=False, detections=[Detection(99, 0.2, 0.2)]),
    ]

    assert scans.led_count(state) == 5


# ------------------------------------------- scans the reconstruction missed


def with_scans(*view_ids) -> MMState:
    state = MMState()
    state.scans = [Scan(view_id=v) for v in view_ids]
    return state


def test_nothing_reconstructed_means_every_scan_is_unplaced():
    assert scans.unplaced(with_scans(0, 1, 2), placed=set()) == [0, 1, 2]


def test_a_scan_the_reconstruction_placed_drops_out():
    assert scans.unplaced(with_scans(0, 1, 2), placed={1}) == [0, 2]


def test_a_scan_still_being_captured_counts():
    """It has no row in the project until it is saved, but it is being seen."""
    state = with_scans(0)

    assert scans.unplaced(state, placed=set(), capturing=1) == [0, 1]


def test_a_captured_scan_is_not_counted_twice_once_saved():
    state = with_scans(0, 1)

    assert scans.unplaced(state, placed=set(), capturing=1) == [0, 1]


def test_a_switched_off_scan_is_not_drawn():
    state = with_scans(0, 1)
    state.scans[0].enabled = False

    assert scans.unplaced(state, placed=set()) == [1]


def test_switching_off_the_last_scan_leaves_the_first():
    state = with_scans(0, 1)
    state.scans[1].enabled = False

    assert scans.unplaced(state, placed=set()) == [0]


def test_the_order_does_not_shift_when_one_is_placed():
    """A camera keeps its place in the row while its neighbours move off."""
    state = with_scans(0, 1, 2, 3)

    assert scans.unplaced(state, placed={0}) == [1, 2, 3]
    assert scans.unplaced(state, placed={0, 2}) == [1, 3]


def test_everything_placed_leaves_nothing_parked():
    assert scans.unplaced(with_scans(0, 1), placed={0, 1}) == []


# ------------------------------------------------------- what a scan is called


def test_a_scan_is_known_by_its_view_id():
    assert scans.name_of(Scan(view_id=3)) == "Scan 3"


def test_a_scan_given_a_name_keeps_it():
    named = Scan(view_id=3, label="Ceiling")

    assert scans.name_of(named) == "Ceiling"


def test_a_view_still_being_captured_is_named_the_same_way():
    """Its camera is already in the scene before the scan has a row."""
    assert scans.name_for(with_scans(), view_id=2) == "Scan 2"


def test_a_saved_scan_is_named_from_the_project():
    state = with_scans(0, 1)
    state.scans[1].label = "From the door"

    assert scans.name_for(state, view_id=1) == "From the door"


def test_the_list_and_the_scene_agree_on_the_name():
    from marimapper.ui.scan_list import describe

    scan = Scan(view_id=4, label="Side on")
    state = MMState()
    state.scans = [scan]

    assert describe(scan).startswith(scans.name_for(state, 4))


# --------------------------------------- the extent every row is drawn across


def ranged(view_id, scan_range="", **changes):
    return Scan(view_id=view_id, scan_range=scan_range, **changes)


def test_nothing_scanned_is_a_span_of_nothing():
    assert scans.span(MMState()) == (0, 0)


def test_the_span_reaches_across_every_scan():
    state = MMState()
    state.scans = [ranged(0, "0-100"), ranged(1, "500-1600")]

    assert scans.span(state) == (0, 1600)


def test_the_span_starts_at_the_lowest_led_anything_covers():
    """Not at zero: a set of scans all up at 500 would be mostly empty."""
    state = MMState()
    state.scans = [ranged(0, "500-600"), ranged(1, "520-600")]

    assert scans.span(state) == (500, 600)


def test_a_switched_off_scan_still_counts_towards_the_span():
    """Its row is still drawn, and would overflow the others without this."""
    state = MMState()
    state.scans = [ranged(0, "0-100"), ranged(1, "0-1600", enabled=False)]

    assert scans.span(state) == (0, 1600)


def test_a_scan_from_before_ranges_spans_what_it_saw():
    state = MMState()
    state.scans = [ranged(0, detections=[Detection(3, 0, 0), Detection(40, 0, 0)])]

    assert scans.span(state) == (3, 40)


def test_a_scan_that_swept_nothing_is_left_out_of_the_span():
    state = MMState()
    state.scans = [ranged(0), ranged(1, "10-20")]

    assert scans.span(state) == (10, 20)


def test_a_range_with_holes_spans_its_outer_bounds():
    assert scans.bounds_of(ranged(0, "100-300,400-404,6")) == (6, 404)


def test_what_a_scan_swept_is_said_as_it_was_typed():
    assert scans.range_of(ranged(0, "0-100,200-300")) == "0-100,200-300"


def test_a_scan_with_no_range_says_how_far_it_reached():
    scan = ranged(0, detections=[Detection(3, 0, 0), Detection(40, 0, 0)])

    assert scans.range_of(scan) == "3-40"


def test_a_scan_with_nothing_at_all_says_nothing():
    assert scans.range_of(ranged(0)) == ""
