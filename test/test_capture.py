"""The scan in flight, on its own: no app, no hardware, no browser."""

from marimapper.ui import ranges
from marimapper.ui.capture import Capture, Stage


def a_capture(leds="0-9", **more):
    return Capture(
        view_id=3, name="06 Nov 14:03:22", led_ids=ranges.parse(leds), **more
    )


def test_it_starts_running_with_nothing_found():
    capture = a_capture()

    assert capture.stage is Stage.RUNNING
    assert not capture.undecided
    assert capture.found() == 0
    assert capture.points() == []


def test_a_hit_and_a_miss_both_count_as_reached():
    capture = a_capture()

    capture.detected(0, (0.25, 0.5))
    capture.detected(1, None)

    assert capture.reached == [0, 1]
    assert capture.found() == 1
    assert capture.points() == [(0.25, 0.5)]


def test_the_led_lit_is_the_next_one_not_reached_yet():
    capture = a_capture("4-6")

    assert capture.lit() == 4
    capture.detected(4, (0.1, 0.1))
    assert capture.lit() == 5
    capture.detected(5, None)
    assert capture.lit() == 6
    capture.detected(6, None)
    assert capture.lit() is None, "the sweep is over"


def test_nothing_is_lit_while_the_scan_waits_on_an_answer():
    capture = a_capture("4-6")
    capture.stage = Stage.UNDECIDED

    assert capture.lit() is None


def test_what_it_found_is_filed_under_its_own_view():
    capture = a_capture()
    capture.detected(4, (0.1, 0.2))

    (led,) = capture.leds_2d()

    assert (led.led_id, led.view_id) == (4, 3)


def test_kept_whole_it_records_everything_it_swept():
    capture = a_capture("0-9")
    capture.detected(0, (0.1, 0.1))

    scan = capture.as_scan()

    assert scan.scan_range == "0-9"
    assert scan.label == "06 Nov 14:03:22", "named for when it started"
    assert scan.view_id == 3


def test_kept_stopped_it_records_only_as_far_as_it_got():
    capture = a_capture("0-9")
    capture.detected(0, (0.1, 0.1))
    capture.detected(1, None)
    capture.detected(2, (0.3, 0.3))

    scan = capture.as_scan(stopped=True)

    assert scan.scan_range == "0-2"
    assert [d.led_id for d in scan.detections] == [0, 2]


def test_the_kept_scan_does_not_share_the_capture_s_list():
    capture = a_capture()
    capture.detected(0, (0.1, 0.1))

    scan = capture.as_scan()
    capture.detected(1, (0.2, 0.2))

    assert len(scan.detections) == 1


def test_holding_remembers_how_it_ended_but_leaves_the_stage_to_scanning():
    capture = a_capture()

    capture.holding(stopped=True, question="Save it?")

    assert not capture.undecided, "the stage is Scanning's to move"
    assert capture.stopped is True
    assert capture.question == "Save it?"


def test_news_is_anything_found_since_the_last_live_rebuild():
    capture = a_capture()
    assert not capture.has_news()

    capture.detected(0, (0.1, 0.1))
    assert capture.has_news()

    capture.sent_live()
    assert not capture.has_news()

    capture.detected(1, None)  # a miss is nothing new to solve with
    assert not capture.has_news()


def test_progress_is_reached_of_total_over_time():
    capture = a_capture("0-9", started_at=100.0)
    capture.detected(0, None)
    capture.detected(1, (0.1, 0.1))

    assert capture.progress(now=104.0) == (2, 10, 4.0)


def test_results_say_which_reached_leds_were_found():
    capture = a_capture()
    capture.detected(0, (0.1, 0.1))
    capture.detected(1, None)

    assert capture.results() == {0: True, 1: False}
