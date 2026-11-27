"""What the 3D scene shows while a scan happens, and after it.

The whole loop is built here, on a port the OS picks, because the thing
under test is the wiring between the pipeline's events, the scans on disk
and what ends up in the scene -- which is exactly what a narrower test
would have to fake away.
"""

import numpy as np

from marimapper.led import LED3D, View
from marimapper.ui.pipeline_events import Detected, ScanFinished
from marimapper.ui.state import Scan


def capturing(app, view_id=0, leds="0-10", **more):
    """Put a scan in flight, as Start Scan would, without any hardware."""
    from marimapper.ui import ranges
    from marimapper.ui.capture import Capture

    app.scanning.capture = Capture(
        view_id=view_id, name="06 Nov 14:03:22", led_ids=ranges.parse(leds), **more
    )
    return app.capture


def placed(view_id: int) -> LED3D:
    led = LED3D(0)
    led.views = [View(view_id, [0, 0, 0], [1, 0, 0, 0])]
    return led


def test_a_browser_starts_on_the_whole_grid(app):
    from marimapper.scene import START_LOOK_AT, START_POSITION

    assert tuple(app.server.initial_camera.position) == START_POSITION
    assert tuple(app.server.initial_camera.look_at) == START_LOOK_AT


def test_nothing_scanned_shows_nothing(app):
    assert app.scene_feed.unplaced_views() == []


def test_a_scan_in_flight_gets_a_camera(app):
    capturing(app)

    views = app.scene_feed.unplaced_views()

    assert [view.view_id for view in views] == [0]


def test_a_scan_in_flight_is_named_for_when_it_started(app):
    """Not "Scan 0": the name it will be kept under, from the moment it runs."""
    capturing(app)

    (view,) = app.scene_feed.unplaced_views()

    assert view.label == "06 Nov 14:03:22"


def test_a_kept_scan_keeps_the_name_it_started_with(app, monkeypatch):
    """Named when it started, not when it finished."""
    monkeypatch.setattr(app.mapping, "request_reconstruction", lambda: None)
    capturing(app)
    app.handle(Detected(4, found=True, view_id=0, point=(0.2, 0.3)))

    app.handle(ScanFinished(view_id=0, kept=True))

    assert [scan.label for scan in app.state.scans] == ["06 Nov 14:03:22"]


def test_detections_land_on_the_camera_as_they_are_found(app):
    capturing(app)

    app.handle(Detected(4, found=True, view_id=0, point=(0.2, 0.3)))
    app.handle(Detected(5, found=False))
    app.handle(Detected(6, found=True, view_id=0, point=(0.4, 0.5)))

    assert app.scene_feed.unplaced_views()[0].detections == [(0.2, 0.3), (0.4, 0.5)]


def test_a_discarded_scan_leaves_no_camera_behind(app):
    capturing(app)
    app.handle(Detected(4, found=True, view_id=0, point=(0.2, 0.3)))

    app.handle(ScanFinished(view_id=0, kept=False))

    assert app.scene_feed.unplaced_views() == []


def test_a_scan_the_reconstruction_placed_leaves_the_row(app):
    app.state.scans = [Scan(view_id=0)]
    app.mapping.leds_3d = [placed(0)]

    assert app.scene_feed.unplaced_views() == []


def seeing(view_id: int, led_ids, **more) -> Scan:
    from marimapper.ui.state import Detection

    return Scan(
        view_id=view_id,
        detections=[Detection(led_id, 0.5, 0.5) for led_id in led_ids],
        **more,
    )


def test_an_unplaced_camera_knows_how_many_leds_others_saw_too(app):
    app.state.scans = [seeing(0, range(0, 20)), seeing(1, range(15, 40))]

    overlaps = {view.view_id: view.overlap for view in app.scene_feed.unplaced_views()}

    assert overlaps == {0: 5, 1: 5}


def test_a_scan_turned_off_overlaps_nothing(app):
    from dataclasses import replace

    app.state.scans = [
        seeing(0, range(20)),
        replace(seeing(1, range(20)), enabled=False),
    ]

    assert app.scene_feed.unplaced_views()[0].overlap == 0


def test_the_scan_in_flight_counts_towards_overlap(app):
    app.state.scans = [seeing(0, range(20))]
    capturing(app, view_id=1)
    for led_id in range(12):
        app.handle(Detected(led_id, found=True, view_id=1, point=(0.5, 0.5)))

    overlaps = {view.view_id: view.overlap for view in app.scene_feed.unplaced_views()}

    assert overlaps == {0: 12, 1: 12}


def test_each_dot_is_in_its_led_s_colour(app):
    """Reconstructed green; seen by two cameras red; by one, yellow."""
    from marimapper import palette

    reconstructed = placed(0)
    reconstructed.point.set_position(1.0, 0.0, 0.0)
    app.state.scans = [seeing(0, [0, 1, 2]), seeing(1, [1])]
    app.mapping.leds_3d = [reconstructed]

    colours = app.scene_feed.scan_views()[0].dot_colors.tolist()

    assert colours == [list(palette.GREEN), list(palette.RED), list(palette.YELLOW)]


def test_a_scan_in_flight_shows_its_dots_once_a_live_map_places_it(app):
    """Its camera used to stay empty until the scan was kept."""
    capturing(app, view_id=0)
    app.handle(Detected(4, found=True, view_id=0, point=(0.2, 0.3)))
    app.mapping.leds_3d = [placed(0)]

    seen = app.scene_feed.scan_views()

    assert seen[0].detections == [(0.2, 0.3)]
    assert seen[0].label == "06 Nov 14:03:22"


def statuses(app) -> dict:
    """Each row's status: the end of its name."""
    return {
        view_id: row.title.content.rsplit(" · ", 1)[1].removesuffix("</span>")
        for view_id, row in app.scan_list._rows.items()
    }


def test_each_scan_says_whether_it_was_reconstructed(app):
    from marimapper.ui.scan_list import POOR_OVERLAP, RECONSTRUCTED, UNRECONSTRUCTIBLE

    app.state.scans = [Scan(view_id=0), Scan(view_id=1)]
    app.mapping.leds_3d = [placed(0)]
    app.render()

    assert statuses(app) == {0: RECONSTRUCTED, 1: POOR_OVERLAP}

    app.state.scans = [seeing(0, range(20)), seeing(1, range(20))]
    app.render()

    assert statuses(app) == {0: RECONSTRUCTED, 1: UNRECONSTRUCTIBLE}


def test_a_status_changes_in_place_without_moving_the_list(app):
    """A note appearing under a row pushed every row below it down."""
    from marimapper.ui.scan_list import NOT_YET, RECONSTRUCTED

    app.state.scans = [Scan(view_id=0), Scan(view_id=1)]
    app.render()
    assert statuses(app) == {0: NOT_YET, 1: NOT_YET}
    built = [row.title for row in app.scan_list._rows.values()]

    app.mapping.leds_3d = [placed(0), placed(1)]
    app.render()

    assert statuses(app) == {0: RECONSTRUCTED, 1: RECONSTRUCTED}
    assert [row.title for row in app.scan_list._rows.values()] == built


def test_statuses_hold_while_the_next_map_is_built(app):
    from marimapper.ui.scan_list import RECONSTRUCTED

    app.state.scans = [Scan(view_id=0), Scan(view_id=1)]
    app.mapping.leds_3d = [placed(0), placed(1)]
    app.render()

    app.state.reconstructing = True
    app.mapping.leds_3d = [placed(0)]  # a live map, mid-rebuild
    app.render()

    assert statuses(app) == {0: RECONSTRUCTED, 1: RECONSTRUCTED}


def sent(app) -> list:
    """Every node the scene sends from here on, by path."""
    names = []
    scene = app.scene._scene
    for method in ("add_camera_frustum", "add_point_cloud"):
        real = getattr(scene, method)

        def recording(name, *args, _real=real, **kwargs):
            names.append(name)
            return _real(name, *args, **kwargs)

        setattr(scene, method, recording)
    return names


def drawn_again(app):
    """A draw as if the redraw limit had passed."""
    app.scene_feed._drawn_at = 0
    app.scene_feed.draw()


def test_the_scene_sends_nothing_when_nothing_has_changed(app):
    """Whether anything changed is the scene's to say, node by node."""
    app.state.scans = [Scan(view_id=0)]
    names = sent(app)

    drawn_again(app)
    drawn_again(app)
    drawn_again(app)

    assert len(names) == 1, names


def test_a_new_detection_resends_only_the_camera_in_flight(app):
    app.state.scans = [Scan(view_id=0)]
    capturing(app, view_id=1)
    drawn_again(app)
    names = sent(app)

    app.handle(Detected(4, found=True, view_id=1, point=(0.2, 0.3)))
    drawn_again(app)

    assert names == ["/parked/unplaced/1/dots"], "only its dots"


def test_a_reconstruction_resends_the_map(app):
    """A new map is a new list, which the scene notices for itself."""
    import numpy as np

    drawn_again(app)
    names = sent(app)
    led = LED3D(0)
    led.point.set_position(1.0, 2.0, 3.0)
    led.views = [View(0, np.zeros(3), np.array([1.0, 0.0, 0.0, 0.0]))]

    app.mapping.show_map([led])
    drawn_again(app)

    assert "/map/0/leds" in names


def test_a_kept_scan_s_points_are_worked_out_once(app, monkeypatch):
    """Collecting every scan's points ten times a second was most of an idle tick."""
    from marimapper.ui import scans as scans_module

    worked_out = []
    real = scans_module.points_for
    monkeypatch.setattr(
        scans_module, "points_for", lambda scan: worked_out.append(1) or real(scan)
    )
    app.state.scans = [Scan(view_id=0), Scan(view_id=1)]

    for _ in range(5):
        drawn_again(app)

    assert len(worked_out) == 2


def test_the_scene_is_not_redrawn_on_every_tick_of_a_scan(app):
    """An image per parked view, encoded and sent, is not a per-tick job."""
    capturing(app)
    app.scene_feed.draw()
    drawn = []
    app.scene.render = lambda *args, **kwargs: drawn.append(args)

    for led in range(10):  # a tick each, well inside the limit
        app.handle(Detected(led, found=True, view_id=0, point=(0.1, 0.1)))
        app.scene_feed.draw()

    assert drawn == []


def test_a_failed_scan_leaves_no_camera_behind(app):
    from marimapper.ui.pipeline_events import ScanFailed

    capturing(app)
    app.handle(Detected(4, found=True, view_id=0, point=(0.2, 0.3)))

    app.handle(ScanFailed("the camera fell over"))
    app.scanning.decide(0, save=False)  # what it found was asked about

    assert app.scene_feed.unplaced_views() == []


def test_opening_a_project_does_not_leave_the_last_ones_map_up(app):
    """Both start at view 0, so the old map would claim the new scans."""
    app.mapping.leds_3d = [placed(0)]
    app.state.name = "second"
    app.state.scans = [Scan(view_id=0)]

    app.mapping.clear_map()  # what opening a project now does first

    assert [view.view_id for view in app.scene_feed.unplaced_views()] == [0]


# --------------------------------------- connecting before there is a camera


def test_scanning_with_no_camera_says_so_rather_than_saying_disconnected(app):
    import pytest

    from marimapper.ui.pipeline_events import PipelineError

    app.state.name = "proj"
    app.pipeline.connected = lambda: True
    app.state.backend_connected = True
    app.state.backend_leds = 600

    with pytest.raises(PipelineError, match="No camera"):
        app.scanning.begin()


def test_scanning_with_no_backend_still_says_to_connect(app):
    import pytest

    from marimapper.ui.pipeline_events import PipelineError

    with pytest.raises(PipelineError, match="Connect to a backend"):
        app.scanning.begin()


def test_the_scan_button_waits_for_prepare(app):
    """Everything is plugged in; nobody has looked through it in the dark."""
    from dataclasses import replace

    app.state.backend_connected = True
    app.state.backend_leds = 600
    app.state.camera_connected = True
    app.sidebar.render(app.state)
    assert app.sidebar.scan_control.scan_button.disabled is True

    app.state.camera = replace(app.state.camera, prepared=True)
    app.sidebar.render(app.state)

    assert app.sidebar.scan_control.scan_button.disabled is False


def ready_to_scan(app):
    from dataclasses import replace

    app.state.backend_connected = True
    app.state.backend_leds = 10
    app.state.camera_connected = True
    app.state.camera = replace(app.state.camera, prepared=True)


def test_a_new_project_scans_the_first_ten_leds():
    from marimapper.ui.state import MMState

    assert MMState().scan_range == "0-9"


def test_the_leds_box_is_greyed_while_start_scan_is_for_other_reasons(app):
    """Nothing to scan with yet: nothing to type for either."""
    app.sidebar.render(app.state)

    assert app.sidebar.scan_control.scan_button.disabled is True
    assert app.sidebar.scan_control.scan_range_text.disabled is True

    ready_to_scan(app)
    app.sidebar.render(app.state)

    assert app.sidebar.scan_control.scan_range_text.disabled is False


def test_a_range_past_the_strip_greys_start_scan_but_not_the_leds_box(app):
    """So the range that is wrong can still be put right."""
    ready_to_scan(app)
    app.state.scan_range = "0-20"
    app.sidebar.render(app.state)

    assert app.sidebar.scan_control.scan_button.disabled is True
    assert app.sidebar.scan_control.scan_range_text.disabled is False
    assert "LEDs only go up to 9 on this backend" in (
        app.sidebar.scan_control.scan_range_summary.content
    )


def test_a_range_written_wrong_offers_examples(app):
    from marimapper.ui.ranges import EXAMPLES

    app.state.scan_range = "0-banana"
    app.sidebar.render(app.state)

    assert EXAMPLES in app.sidebar.scan_control.scan_range_summary.content


def test_the_backend_button_sits_under_its_settings(app):
    """However many settings the chosen driver turns out to have."""
    from marimapper.ui.ui_style import BELOW_EVERYTHING

    app.led_backend.choose("ArtNet")  # five settings
    settings = list(app.led_backend.ui.handles.values())

    assert settings, "ArtNet should have declared some"
    assert all(
        handle.order < app.sidebar.led_driver_connect.order for handle in settings
    )
    assert app.sidebar.led_driver_connect.order == BELOW_EVERYTHING


def test_the_backend_button_changes_colour_when_it_is_up(app):
    app.sidebar.render(app.state)
    free = app.sidebar.led_driver_connect.color

    app.state.backend_connected = True
    app.state.backend_leds = 600
    app.sidebar.render(app.state)

    assert app.sidebar.led_driver_connect.color != free


# ------------------------- a camera the reconstruction placed keeps its face


def test_a_placed_camera_still_carries_what_it_saw(app):
    """Losing the picture the moment a scan succeeds loses it exactly when it
    starts being worth comparing against the model."""
    from dataclasses import replace
    from marimapper.ui.state import Detection, Scan

    app.state.scans = [
        Scan(view_id=0, detections=[Detection(0, 0.25, 0.5)]),
        Scan(view_id=1, label="from the left", detections=[Detection(1, 0.75, 0.5)]),
    ]

    seen = app.scene_feed.scan_views()

    assert sorted(seen) == [0, 1]
    assert seen[0].detections == [(0.25, 0.5)]
    assert seen[1].label == "from the left"

    # and a switched-off scan is not a camera worth drawing
    app.state.scans = [replace(app.state.scans[0], enabled=False), app.state.scans[1]]
    assert sorted(app.scene_feed.scan_views()) == [1]


def test_the_scene_is_handed_every_scan_not_just_the_lost_ones(app):
    from marimapper.ui.state import Detection, Scan

    drawn = {}
    app.scene.render = lambda leds, unplaced=(), seen=None, disabled=(): drawn.update(
        leds=leds, unplaced=list(unplaced), seen=seen, disabled=list(disabled)
    )
    app.state.scans = [Scan(view_id=0, detections=[Detection(0, 0.25, 0.5)])]
    app.scene_feed._drawn_at = 0

    app.scene_feed.draw()

    assert sorted(drawn["seen"]) == [0]


# ------------------------------------------------- which camera is which


def test_the_scan_running_is_marked_so_whether_parked_or_placed(app):
    app.state.scans = [Scan(view_id=0)]
    capturing(app, view_id=1)
    app.handle(Detected(4, found=True, view_id=1, point=(0.2, 0.3)))

    parked = {view.view_id: view.active for view in app.scene_feed.unplaced_views()}
    seen = app.scene_feed.scan_views()

    assert parked == {0: False, 1: True}
    assert seen[1].active and not seen[0].active


def test_scans_turned_off_are_parked_with_what_they_saw(app):
    from marimapper.ui.state import Detection

    app.state.scans = [
        Scan(view_id=0, detections=[Detection(0, 0.1, 0.2)]),
        Scan(view_id=1, enabled=False, detections=[Detection(0, 0.3, 0.4)]),
    ]

    (off,) = app.scene_feed.disabled_views()

    assert off.view_id == 1 and off.disabled
    assert off.detections == [(0.3, 0.4)]
    assert 1 not in app.scene_feed.scan_views()


# ---------------------------------------------- the chosen view's shadow


def strip_of(count: int) -> list:
    leds = []
    for led_id in range(count):
        led = placed(0)
        led.led_id = led_id
        led.point.position = np.array([float(led_id), 1.0, 2.0])
        leds.append(led)
    return leds


def test_the_app_draws_the_chosen_view_s_shadow(app):
    from marimapper.scene import SHADOW_ROOT

    app.mapping.leds_3d = strip_of(3)
    app.state.flat_view = "z"
    app.scene_feed._drawn_at = 0
    app.scene_feed.draw()

    assert app.scene._shadow_root == f"{SHADOW_ROOT}/back"
    assert f"{SHADOW_ROOT}/back/leds" in app.scene._shadow_nodes


def test_the_app_draws_no_shadow_for_none(app):
    app.mapping.leds_3d = strip_of(3)
    app.state.flat_view = "z"
    app.scene_feed._drawn_at = 0
    app.scene_feed.draw()

    app.state.flat_view = "none"
    app.scene_feed._drawn_at = 0
    app.scene_feed.draw()

    assert app.scene._shadow_root is None
    assert app.scene._shadow_nodes == set()
