"""The movement check's dropdown, and how its numbers are said."""

import pytest

from marimapper.ui import movement


@pytest.mark.parametrize(
    "share, said",
    [(0.01, "1%"), (0.005, "0.5%"), (0.0234, "2.3%"), (0.04, "4%"), (0.0, "0%")],
)
def test_a_share_of_the_picture_is_said_as_a_percentage(share, said):
    assert movement.percent(share) == said


def test_a_share_can_be_said_more_finely():
    assert movement.percent(0.0104, places=2) == "1.04%"
    assert movement.percent(0.01, places=2) == "1%"


def test_off_is_off_whatever_the_tolerance():
    assert movement.label(False, 0.02) == "Off"


def test_each_level_is_named_with_its_number():
    assert movement.label(True, 0.01) == "Normal (1%)"
    assert movement.label(True, 0.005) == "Strict (0.5%)"


@pytest.mark.parametrize("chosen", movement.choices(0.03))
def test_every_entry_turns_back_into_what_it_stands_for(chosen):
    tolerance = movement.tolerance_from(chosen, 0.03)

    if chosen == movement.OFF:
        assert tolerance is None
    else:
        assert movement.label(True, tolerance) == chosen


def test_the_levels_are_offered_tightest_first_after_off():
    assert movement.choices(0.01) == (
        "Off",
        "Strict (0.5%)",
        "Normal (1%)",
        "Loose (2%)",
        "Very loose (4%)",
    )


def test_a_tolerance_none_of_the_levels_is_offered_last():
    assert movement.choices(0.03)[-1] == "3%"
    assert movement.tolerance_from("3%", 0.03) == pytest.approx(0.03)


def test_a_new_project_s_tolerance_is_the_camera_loop_s_fallback():
    """Two copies of one number: the UI's must not import the camera thread's."""
    from marimapper.processes.camera_loop import MOVEMENT_TOLERANCE
    from marimapper.ui.state import MMState

    assert movement.NORMAL == MOVEMENT_TOLERANCE
    assert MMState().movement_tolerance == movement.NORMAL
