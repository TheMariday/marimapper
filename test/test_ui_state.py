import numpy as np
import json
from dataclasses import fields, is_dataclass, replace

import pytest

from marimapper.led import CURVED
from marimapper.ui.state import Detection, MMState, Project, Scan
from marimapper.ui.transform import Transform


def test_runtime_fields_are_not_saved():
    """Every Session field, without having to name each one here."""
    from dataclasses import fields

    from marimapper.ui.state import Session

    saved = MMState().to_json()

    assert not {f.name for f in fields(Session)} & set(saved)


def changed(value):
    """Something of the same kind that is not the default."""
    if value is None:  # the webcam's index, until one is chosen
        return 2
    if isinstance(value, bool):
        return not value
    if isinstance(value, (int, float)):
        return value + 3
    if isinstance(value, str):
        return value + "x"
    if isinstance(value, dict):
        return {**value, "a driver": {"address": "10.0.0.1"}}
    if isinstance(value, list):
        return [*value, Scan(view_id=2, label="front", scan_range="0-9")]
    if isinstance(value, Transform):
        return Transform((1.0, 2.0, 3.0), (0.0, 1.0, 0.0, 0.0))
    if is_dataclass(value):
        return replace(
            value, **{f.name: changed(getattr(value, f.name)) for f in fields(value)}
        )
    raise AssertionError(f"say here how to change a {type(value).__name__}")


def test_every_project_setting_survives_a_save_and_load():
    """Every field, changed from its default, and through JSON as a file is:
    a setting added later is covered without being named here."""
    state = MMState()
    for f in fields(Project):
        setattr(state, f.name, changed(getattr(state, f.name)))
    state.gap_shape = CURVED  # one of a few: anything else loads as straight

    loaded = MMState()
    loaded.load_json(json.loads(json.dumps(state.to_json())))

    for f in fields(Project):
        assert getattr(loaded, f.name) == getattr(state, f.name), f.name
        assert getattr(loaded, f.name) != getattr(MMState(), f.name), f.name


def test_a_scan_keeps_its_detections_through_a_round_trip():
    state = MMState(name="highbeam")
    state.scans.append(
        Scan(
            view_id=0,
            scan_range="0-2",
            detections=[Detection(0, 0.25, 0.5), Detection(2, 0.125, 0.75)],
        )
    )

    loaded = MMState()
    loaded.load_json(state.to_json())

    assert loaded.scans == state.scans


def test_detections_are_saved_as_one_line_per_scan():
    """The file is written indented for a person; detections must not blow it up."""

    def lines(detections: int) -> int:
        state = MMState(name="highbeam")
        found = [Detection(i, 0.5, 0.5) for i in range(detections)]
        state.scans.append(Scan(view_id=0, detections=found))
        return len(json.dumps(state.to_json(), indent=4).splitlines())

    # however many settings the project gains, 100 detections cost no lines
    assert lines(100) == lines(1)
    assert isinstance(
        MMState(scans=[Scan(view_id=0)]).to_json()["scans"][0]["detections"], str
    )


def test_a_detection_saved_with_more_precision_than_it_needs_still_loads():
    state = MMState()
    state.scans.append(Scan(view_id=0, detections=[Detection(0, 1 / 3, 2 / 3)]))

    loaded = MMState()
    loaded.load_json(state.to_json())

    only = loaded.scans[0].detections[0]
    assert round(only.u, 6) == round(1 / 3, 6)
    assert round(only.v, 6) == round(2 / 3, 6)


def test_absent_keys_fall_back_to_defaults():
    # a field left out takes its default, as in a new project
    state = MMState()
    state.load_json({"name": "old", "backend": "WLED"})

    assert state.name == "old"
    assert state.backend == "WLED"
    assert state.led_fill == MMState().led_fill
    assert state.scans == []


@pytest.mark.parametrize("scale, size", [(1.0, 0.3), (2.0, 0.6)])
def test_an_led_size_saved_as_a_multiple_opens_as_the_same_size(scale, size):
    """LED size was a multiple of a sphere 0.3 across before it was a width
    in scene units: kept as it was, the glowstick example's LEDs drew a
    third of the size."""
    from marimapper.scene import LED_SIZE

    state = MMState()
    state.load_json({"name": "glowstick", "led_scale": scale})

    assert np.isclose(state.led_size, size)
    assert MMState().led_size == LED_SIZE


def test_an_led_size_in_scene_units_wins_over_an_old_multiple():
    state = MMState()
    state.load_json({"name": "glowstick", "led_scale": 2.0, "led_size": 0.4})

    assert state.led_size == 0.4


def test_absent_keys_do_not_keep_the_last_project_s_values():
    """A project saved before a setting existed opened with whatever the
    project before it had chosen: the tractor came up filling gaps curved."""
    state = MMState()
    state.load_json(
        {
            "name": "glowstick",
            "gap_shape": "curved",
            "led_fill": 9,
            "show_strips": False,
        }
    )

    state.load_json({"name": "tractor"})

    fresh = MMState()
    assert state.name == "tractor"
    assert state.gap_shape == fresh.gap_shape == "straight"
    assert state.led_fill == fresh.led_fill
    assert state.show_strips is fresh.show_strips is True


@pytest.mark.parametrize("shape", ["spline", None])
def test_a_gap_shape_from_a_later_version_opens_as_straight(shape):
    """Kept, every map with a gap to fill failed to reconstruct."""
    state = MMState()

    state.load_json({"name": "tractor", "gap_shape": shape})

    assert state.name == "tractor"
    assert state.gap_shape == "straight"


def test_a_fresh_state_owes_a_redraw():
    # it has never been drawn, so it is owed one
    assert MMState().dirty()


def test_assigning_owes_a_redraw():
    state = MMState()

    state.led_fill = 3

    assert state.dirty()


def test_several_writes_still_only_owe_one_redraw():
    # nothing to group by hand: the loop draws once however many changed
    state = MMState()

    state.led_fill = 1
    state.scan_range = "0-2"
    state.name = "whatever"

    assert state.dirty()

    state.redrawn()
    assert not state.dirty()


def test_loading_a_project_owes_one_redraw():
    state = MMState()

    state.load_json({"name": "x", "led_fill": 9})

    assert state.dirty()
    state.redrawn()
    assert not state.dirty()


def test_something_the_state_cannot_see_can_still_ask():
    # which cameras are open isn't in the state, but the rows show it
    state = MMState()
    state.redrawn()

    state.ask_for_redraw()

    assert state.dirty()


def test_being_redrawn_does_not_itself_owe_another():
    state = MMState()
    state.led_fill = 5

    state.redrawn()

    assert not state.dirty(), "clearing the flag must not set it again"


def test_render_refuses_to_run_off_the_loop(tmp_path, monkeypatch):
    """The one rule the UI rests on, checked rather than hoped for."""
    import threading

    monkeypatch.chdir(tmp_path)

    from marimapper.ui.app import MarimapperUI

    ui = MarimapperUI()
    try:
        ui.tick()  # claims the loop thread

        refused = []

        def from_somewhere_else():
            try:
                ui.render()
            except RuntimeError as error:
                refused.append(str(error))

        other = threading.Thread(target=from_somewhere_else)
        other.start()
        other.join(timeout=5)

        assert refused, "render() ran on a thread that is not the loop"
        assert "off the loop" in refused[0]

        ui.render()  # the loop itself is still fine
    finally:
        ui.jobs.wait()
        ui.pipeline.close()
        ui.camera_watcher.stop()
        ui.server.stop()


# ------------------------------------- a project file that cannot be read


def test_a_project_that_fails_half_way_changes_nothing():
    """Otherwise the state becomes a mixture of two projects, and is saved."""
    state = MMState()
    state.load_json({"name": "good", "scans": [{"view_id": 0}], "led_fill": 3})
    before = state.to_json()

    with pytest.raises((TypeError, AttributeError)):
        # name and backend are read before scans, so a broken scans used to
        # leave the first two swapped and the rest of the project behind
        state.load_json({"name": "broken", "backend": "WLED", "scans": "not a list"})

    assert state.to_json() == before


def test_a_field_this_build_does_not_know_is_left_out_at_any_depth():
    """A project saved by a later version opens, without what it added."""
    state = MMState()

    state.load_json(
        {
            "name": "later",
            "lighting": "moody",
            "camera": {"device": 2, "zoom": 9},
            "map_transform": {"scale": 2.0},
            "scans": [{"view_id": 3, "label": "a", "colour": "red"}],
        }
    )

    assert state.name == "later"
    assert state.camera.device == 2
    assert state.map_transform == MMState().map_transform
    assert [(scan.view_id, scan.label) for scan in state.scans] == [(3, "a")]


def test_what_goes_wrong_reaches_the_caller():
    """The loop turns it into something the user sees, so it must be raised
    rather than quietly leaving half a project behind."""
    state = MMState()

    with pytest.raises(TypeError, match="not iterable"):
        state.load_json({"scans": 7})


def test_a_new_project_uses_the_most_forgiving_camera_model():
    """SIMPLE_PINHOLE fits the fewest lens values, so it places cameras from
    the fewest LEDs."""
    assert MMState().camera_model == "SIMPLE_PINHOLE"


def test_a_new_project_allows_the_camera_one_percent_of_movement():
    assert MMState().movement_tolerance == 0.01


def test_a_project_saved_before_the_movement_tolerance_allows_one_percent():
    state = MMState()

    state.load_json({"name": "old", "check_movement": True})

    assert state.movement_tolerance == 0.01
