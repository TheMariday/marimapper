import json

import pytest

from marimapper.ui.state import CameraConfig, Detection, MMState, Scan


def test_runtime_fields_are_not_saved():
    """Every Session field, without having to name each one here."""
    from dataclasses import fields

    from marimapper.ui.state import Session

    saved = MMState().to_json()

    assert not {f.name for f in fields(Session)} & set(saved)


def test_the_led_prepare_blinks_is_saved():
    """On an awkward rig, only some of them are visible from the camera."""
    state = MMState()
    state.test_led = 400

    assert state.to_json()["test_led"] == 400


def test_round_trip_preserves_settings_and_scans():
    state = MMState(name="highbeam", backend="FCMega", led_fill=4)
    state.scans.append(Scan(view_id=0, label="front"))

    loaded = MMState()
    loaded.load_json(state.to_json())

    assert loaded.to_json() == state.to_json()
    assert loaded.scans == [Scan(view_id=0, label="front")]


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
    state = MMState(name="highbeam")
    state.scans.append(
        Scan(view_id=0, detections=[Detection(i, 0.5, 0.5) for i in range(100)])
    )

    written = json.dumps(state.to_json(), indent=4)

    assert isinstance(state.to_json()["scans"][0]["detections"], str)
    assert len(written.splitlines()) < 60  # not 100 more for the detections


def test_a_detection_saved_with_more_precision_than_it_needs_still_loads():
    state = MMState()
    state.scans.append(Scan(view_id=0, detections=[Detection(0, 1 / 3, 2 / 3)]))

    loaded = MMState()
    loaded.load_json(state.to_json())

    only = loaded.scans[0].detections[0]
    assert round(only.u, 6) == round(1 / 3, 6)
    assert round(only.v, 6) == round(2 / 3, 6)


def test_a_scan_saved_before_detections_were_kept_loads_without_them():
    """Its CSV is an export now, and an export is never read back in."""
    state = MMState()

    state.load_json({"scans": [{"view_id": 3, "filename": "old.csv", "led_count": 9}]})

    assert state.scans == [Scan(view_id=3)]
    assert state.scans[0].detections == []


def test_absent_keys_fall_back_to_defaults():
    # a project file written by an older version won't have every key
    state = MMState()
    state.load_json({"name": "old", "backend": "WLED"})

    assert state.name == "old"
    assert state.backend == "WLED"
    assert state.led_fill == MMState().led_fill
    assert state.scans == []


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


def test_a_camera_setting_this_build_does_not_know_is_dropped():
    """A scan already tolerates this; the camera used to raise instead."""
    state = MMState()

    state.load_json({"name": "from a newer build", "camera": {"device": 2, "zoom": 9}})

    assert state.camera.device == 2
    assert state.name == "from a newer build"


def test_a_project_saved_before_cameras_still_opens():
    state = MMState()

    state.load_json({"name": "old", "camera": None})

    assert state.camera == CameraConfig()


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


def test_a_project_keeps_the_model_it_was_saved_with():
    state = MMState()

    state.load_json({"name": "old", "camera_model": "SIMPLE_RADIAL"})

    assert state.camera_model == "SIMPLE_RADIAL"


def test_a_new_project_allows_the_camera_one_percent_of_movement():
    assert MMState().movement_tolerance == 0.01


def test_a_project_saved_before_the_movement_tolerance_allows_one_percent():
    state = MMState()

    state.load_json({"name": "old", "check_movement": True})

    assert state.movement_tolerance == 0.01


def test_the_movement_tolerance_is_saved_with_the_project():
    state = MMState()
    state.movement_tolerance = 0.04

    again = MMState()
    again.load_json(state.to_json())

    assert again.movement_tolerance == 0.04
