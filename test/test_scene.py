import numpy as np
import pytest

from marimapper.led import LED3D, View
from marimapper.scene import (
    MAX_STRIP_DISTANCE,
    UnplacedView,
    get_all_views,
    strip_segments,
)


def led_at(led_id: int, position) -> LED3D:
    led = LED3D(led_id)
    led.point.position = np.array(position, dtype=float)
    return led


def test_consecutive_leds_are_joined():
    leds = [led_at(0, (0, 0, 0)), led_at(1, (1, 0, 0)), led_at(2, (2, 0, 0))]

    assert strip_segments(leds).tolist() == [[0, 1], [1, 2]]


def test_a_gap_in_led_ids_is_not_joined():
    leds = [led_at(0, (0, 0, 0)), led_at(5, (1, 0, 0))]

    assert len(strip_segments(leds)) == 0


def test_neighbours_too_far_apart_are_not_joined():
    # LEDs are rescaled to sit 1.0 apart, so this is a jump across the model
    leds = [led_at(0, (0, 0, 0)), led_at(1, (MAX_STRIP_DISTANCE + 0.1, 0, 0))]

    assert len(strip_segments(leds)) == 0


def test_segments_index_the_led_list_not_led_ids():
    # led_ids need not start at zero or match list positions
    leds = [led_at(7, (0, 0, 0)), led_at(8, (1, 0, 0))]

    assert strip_segments(leds).tolist() == [[0, 1]]


def test_no_leds_gives_an_empty_segment_array():
    segments = strip_segments([])

    assert len(segments) == 0
    assert segments.shape == (0, 2)


def test_views_are_collected_once_each():
    first = View(0, np.zeros(3), np.array([1.0, 0, 0, 0]))
    second = View(1, np.ones(3), np.array([1.0, 0, 0, 0]))

    a, b = led_at(0, (0, 0, 0)), led_at(1, (1, 0, 0))
    a.views = [first, second]
    b.views = [first]  # shared with a, and must not appear twice

    assert [view.view_id for view in get_all_views([a, b])] == [0, 1]


def test_no_leds_means_no_views():
    assert get_all_views([]) == []


# ---------------------------------------------- scans with nowhere to be yet


def test_a_detection_is_drawn_where_it_was_seen():
    from marimapper.scene import DOT_COLOR, PLANE_PIXELS, detection_image

    image = detection_image([(0.0, 0.0), (1.0, 1.0)])

    assert image.shape == (PLANE_PIXELS, PLANE_PIXELS, 3)
    assert tuple(image[0, 0]) == DOT_COLOR
    assert tuple(image[-1, -1]) == DOT_COLOR


def test_the_plane_is_drawn_the_way_the_frame_stored_it():
    """Neither the plane nor colmap turns a detection over.

    Both take the frame's own coordinates, so the picture is the frame as the
    camera saw it: top right stays top right.
    """
    from marimapper.scene import DOT_COLOR, PLANE_PIXELS, detection_image

    image = detection_image([(1.0, 0.0)])  # the frame's top right

    assert tuple(image[0, PLANE_PIXELS - 1]) == DOT_COLOR
    assert tuple(image[PLANE_PIXELS - 1, 0]) != DOT_COLOR


def test_the_plane_and_the_reconstruction_agree():
    """The one that matters: the picture says what the model was told."""
    import numpy as np
    from marimapper.database_populator import ARBITRARY_SCALE, keypoints_by_view
    from marimapper.led import LED2D, Point2D
    from marimapper.scene import DOT_COLOR, PLANE_PIXELS, detection_image

    seen = (0.8, 0.3)
    led = LED2D(0, 0, Point2D(*seen))

    keypoint = keypoints_by_view([led], {0})[0][0] / ARBITRARY_SCALE
    image = detection_image([seen])
    drawn = np.argwhere(np.all(image == DOT_COLOR, axis=-1))
    centre = drawn.mean(axis=0) / (PLANE_PIXELS - 1)

    # the plane is (row, column) and the keypoint is (x, y)
    assert np.allclose(centre[::-1], keypoint, atol=0.02)


def test_an_empty_scan_draws_an_empty_plane():
    from marimapper.scene import PLANE_BACKGROUND, detection_image

    image = detection_image([])

    assert (image == np.array(PLANE_BACKGROUND)).all()


def test_a_detection_outside_the_image_does_not_fall_off_it():
    from marimapper.scene import detection_image

    detection_image([(-0.5, 2.0), (99.0, -99.0)])  # no IndexError


def test_each_parked_camera_stands_beside_the_last():
    from marimapper.scene import row_position, row_spacing

    spacing = row_spacing()
    first, second = row_position(0, spacing), row_position(1, spacing)

    assert second[0] - first[0] == spacing
    assert first[1:] == second[1:]  # abreast, not nearer or higher


def test_the_row_stands_clear_of_where_the_model_goes():
    from marimapper.scene import ROW_DISTANCE, row_position, row_spacing

    assert row_position(0, row_spacing()) == (0.0, 0.0, ROW_DISTANCE)


def rotation_of(wxyz) -> np.ndarray:
    """The rotation a viser-style wxyz quaternion means.

    pycolmap takes quaternions xyzw and viser writes them wxyz, which is the
    one thing about this pair worth being explicit about.
    """
    import pycolmap

    return pycolmap.Rotation3d(np.array(wxyz)[[1, 2, 3, 0]]).matrix()


def test_a_parked_camera_looks_back_at_where_the_model_goes():
    from marimapper.scene import ROW_ROTATION

    rotation = rotation_of(ROW_ROTATION)
    forward = rotation @ np.array([0.0, 0.0, 1.0])  # a camera looks down +z

    assert np.allclose(forward, [0.0, 0.0, -1.0])  # parked at +z, facing back


def test_a_parked_camera_hangs_its_image_the_right_way_up():
    """A camera's local +y is image-DOWN, which is the easy one to get wrong.

    Turning the camera about the up axis points it the right way and leaves
    the image plane upside down, which looks almost right.
    """
    from marimapper.scene import ROW_ROTATION

    rotation = rotation_of(ROW_ROTATION)
    image_down = rotation @ np.array([0.0, 1.0, 0.0])

    assert np.allclose(image_down, [0.0, -1.0, 0.0])  # down in the world too


def test_a_parked_camera_is_a_real_rotation():
    from marimapper.scene import ROW_ROTATION

    rotation = rotation_of(ROW_ROTATION)

    assert np.isclose(np.linalg.det(rotation), 1.0)  # not a mirror


def test_a_cameras_name_is_written_on_its_own_image_plane():
    from marimapper.scene import PLANE_BACKGROUND, detection_image

    named = detection_image([], "Scan 3")
    blank = detection_image([], "")

    assert (blank == np.array(PLANE_BACKGROUND)).all()
    assert not (named == np.array(PLANE_BACKGROUND)).all()


def test_the_name_goes_in_the_corner_and_leaves_the_rest_for_detections():
    from marimapper.scene import PLANE_BACKGROUND, PLANE_PIXELS, detection_image

    image = detection_image([], "Scan 3")
    below = image[PLANE_PIXELS // 2 :]

    assert (below == np.array(PLANE_BACKGROUND)).all()


def test_a_placed_camera_is_drawn_with_its_picture():
    from marimapper.led import LED3D, Point3D, View
    from marimapper.scene import SceneRenderer, UnplacedView

    class Spy:
        def __init__(self):
            self.frustums = []
            self.gizmos = []

        def set_up_direction(self, _):
            pass

        def add_frame(self, *a, **k):
            pass

        def add_grid(self, *a, **k):
            pass

        def add_transform_controls(self, name, **k):
            self.gizmos.append(name)
            return type("Gizmo", (), {"remove": lambda self: None})()

        def add_camera_frustum(self, path, **kwargs):
            self.frustums.append((path, kwargs))

        def add_point_cloud(self, *a, **k):
            pass

        def add_line_segments(self, *a, **k):
            pass

        def remove_by_name(self, *a, **k):
            pass

    led = LED3D(0)
    led.point = Point3D()
    led.point.set_position(0.0, 0.0, 0.0)
    led.views = [View(3, np.zeros(3), (1.0, 0.0, 0.0, 0.0))]

    spy = Spy()
    SceneRenderer(spy).render(
        [led], seen={3: UnplacedView(3, [(0.25, 0.5)], label="from the left")}
    )

    placed = [k for path, k in spy.frustums if path.endswith("/views/3")]
    assert placed, "the placed camera was not drawn"
    assert placed[0]["image"] is not None, "it lost its detections"


def test_the_floor_is_laid_in_the_plane_the_scene_stands_on():
    from marimapper.scene import GRID_PLANE

    assert GRID_PLANE == "xz", "the scene is y-up, so the floor is xz"


# ------------------------------------------------- one pixel per detection


def a_strip(count, spacing):
    """`count` detections in a line, `spacing` apart across the frame."""
    return [(0.1 + i * spacing, 0.5) for i in range(count)]


def test_a_detection_is_one_pixel():
    import numpy as np
    from marimapper.scene import DOT_COLOR, detection_image

    image = detection_image([(0.5, 0.5)])

    assert int(np.all(image == DOT_COLOR, axis=-1).sum()) == 1


def test_a_crowded_strip_lights_no_more_than_it_has_detections():
    """Dots wider than the gap between them came out as one orange shape.

    Five across is twenty-five pixels each; a strip puts its LEDs a few
    apart, so they swallowed one another.
    """
    import numpy as np
    from marimapper.scene import DOT_COLOR, detection_image

    strip = a_strip(560, spacing=0.0014)
    lit = np.all(detection_image(strip) == DOT_COLOR, axis=-1)

    assert lit.sum() <= len(strip)


def test_two_detections_at_the_same_place_are_one_pixel():
    import numpy as np
    from marimapper.scene import DOT_COLOR, detection_image

    image = detection_image([(0.5, 0.5)] * 20)

    assert int(np.all(image == DOT_COLOR, axis=-1).sum()) == 1


def test_there_is_one_camera_of_space_between_each():
    """Their image planes are the point of the row, so they want room."""
    from marimapper.scene import frustum_width, row_spacing

    gap = row_spacing() - frustum_width()

    assert gap == pytest.approx(frustum_width())


def test_the_row_opens_out_when_the_frustums_do():
    """Spacing is in camera widths, so one constant cannot outgrow the other."""
    from marimapper import scene

    before = scene.row_spacing()
    try:
        scene.FRUSTUM_SCALE *= 3
        assert scene.row_spacing() == pytest.approx(before * 3)
    finally:
        scene.FRUSTUM_SCALE /= 3


# ---------------------------------- one handle that moves the whole map


class Gizmo:
    def __init__(self, name, **made_with):
        self.name = name
        self.removed = False
        self.__dict__.update(made_with)  # disable_axes and the rest

    def remove(self):
        self.removed = True


class Scene:
    """Enough viser to see what a render asks for."""

    def __init__(self):
        self.paths = []
        self.gizmos = []
        self.removed = []

    def set_up_direction(self, _):
        pass

    def add_frame(self, name, **k):
        pass

    def add_grid(self, name, **k):
        pass

    def add_transform_controls(self, name, **k):
        gizmo = Gizmo(name, **k)
        self.gizmos.append(gizmo)
        return gizmo

    def add_camera_frustum(self, name, **k):
        self.paths.append(name)

    def add_point_cloud(self, name, **k):
        self.paths.append(name)

    def add_line_segments(self, name, **k):
        self.paths.append(name)

    def remove_by_name(self, name):
        self.removed.append(name)


def a_map():
    led = LED3D(0)
    led.point.set_position(0.0, 0.0, 0.0)
    led.views = [View(3, np.zeros(3), (1.0, 0.0, 0.0, 0.0))]
    return [led]


def test_everything_a_map_owns_hangs_under_its_gizmo():
    """Dragging it has to move the LEDs and the cameras together."""
    from marimapper.scene import SceneRenderer, map_path

    scene = Scene()
    SceneRenderer(scene).render(a_map(), unplaced=[UnplacedView(9, [(0.5, 0.5)])])

    root = map_path(0)
    assert scene.gizmos[0].name == root
    assert scene.paths, "nothing was drawn"
    for path in scene.paths:
        assert path.startswith(root + "/"), f"{path} would not move with the map"


def test_the_gizmo_is_made_once_however_often_the_map_redraws():
    """Rebuilt, it would snap to the origin under whoever was dragging it."""
    from marimapper.scene import SceneRenderer

    scene = Scene()
    renderer = SceneRenderer(scene)

    for _ in range(5):
        renderer.render(a_map())

    assert len(scene.gizmos) == 1


def test_a_second_map_gets_its_own_node_and_its_own_handle():
    """colmap can return more than one; today we draw the largest."""
    from marimapper.scene import SceneRenderer, map_path

    scene = Scene()
    renderer = SceneRenderer(scene)

    renderer.render(a_map(), map_index=0)
    renderer.render(a_map(), map_index=1)

    assert [g.name for g in scene.gizmos] == [map_path(0), map_path(1)]
    assert map_path(0) != map_path(1)


def test_clearing_forgets_the_way_anyone_had_turned_it():
    from marimapper.scene import SceneRenderer

    scene = Scene()
    renderer = SceneRenderer(scene)
    renderer.render(a_map())

    renderer.clear()

    assert scene.gizmos[0].removed is True
    assert renderer.gizmo(0) is not scene.gizmos[0], "it kept the old handle"


def test_there_is_no_handle_until_there_is_a_map():
    """Nothing to turn the right way up before anything is reconstructed."""
    from marimapper.scene import SceneRenderer

    scene = Scene()
    renderer = SceneRenderer(scene)

    renderer.render([], unplaced=[UnplacedView(9, [(0.5, 0.5)])])
    (gizmo,) = scene.gizmos
    assert gizmo.disable_axes and gizmo.disable_sliders and gizmo.disable_rotations

    renderer.render(a_map())
    assert not (gizmo.disable_axes or gizmo.disable_sliders or gizmo.disable_rotations)

    renderer.render([])
    assert gizmo.disable_axes and gizmo.disable_sliders and gizmo.disable_rotations


def test_the_parked_cameras_are_not_hidden_with_the_handle():
    """They hang under it, so making it invisible would take them too."""
    from marimapper.scene import SceneRenderer

    scene = Scene()
    SceneRenderer(scene).render([], unplaced=[UnplacedView(9, [(0.5, 0.5)])])

    assert getattr(scene.gizmos[0], "visible", True)
    assert scene.paths, "the parked camera was not drawn"


# ------------------------------------------------- sending only what changed


class Counting(Scene):
    """Writes down every node sent, by path."""

    def __init__(self):
        super().__init__()
        self.sent = []

    def add_camera_frustum(self, name, **k):
        self.sent.append(name)
        super().add_camera_frustum(name, **k)

    def add_point_cloud(self, name, **k):
        self.sent.append(name)
        super().add_point_cloud(name, **k)


def test_drawing_the_same_scene_twice_sends_nothing_the_second_time():
    from marimapper.scene import SceneRenderer

    scene = Counting()
    renderer = SceneRenderer(scene)
    leds = a_map()
    parked = [UnplacedView(9, [(0.5, 0.5)], label="a")]

    renderer.render(leds, parked)
    scene.sent.clear()
    renderer.render(leds, parked)

    assert scene.sent == []


def test_a_scan_in_flight_resends_only_its_own_camera():
    """It used to resend every camera and the whole map on each detection."""
    from marimapper.scene import SceneRenderer, map_path

    scene = Counting()
    renderer = SceneRenderer(scene)
    leds = a_map()
    renderer.render(leds, [UnplacedView(8, [(0.1, 0.1)]), UnplacedView(9, [])])
    scene.sent.clear()

    renderer.render(
        leds, [UnplacedView(8, [(0.1, 0.1)]), UnplacedView(9, [(0.5, 0.5)])]
    )

    assert scene.sent == [f"{map_path(0)}/unplaced/9"]


def test_a_new_reconstruction_resends_the_map():
    from marimapper.scene import SceneRenderer, map_path

    scene = Counting()
    renderer = SceneRenderer(scene)
    renderer.render(a_map())
    scene.sent.clear()

    renderer.render(a_map())  # a new list, as every reconstruction is

    assert f"{map_path(0)}/leds" in scene.sent


def test_a_node_taken_away_and_brought_back_is_sent_again():
    from marimapper.scene import SceneRenderer, map_path

    scene = Counting()
    renderer = SceneRenderer(scene)
    parked = [UnplacedView(9, [(0.5, 0.5)])]
    renderer.render([], parked)
    renderer.render([], [])
    scene.sent.clear()

    renderer.render([], parked)

    assert scene.sent == [f"{map_path(0)}/unplaced/9"]


def test_strip_lines_are_worked_out_once_per_map(monkeypatch):
    """Working them out on every render was half a mid-scan tick."""
    from marimapper import scene as scene_module
    from marimapper.scene import SceneRenderer, map_path

    worked_out = []
    real = scene_module.strip_segments
    monkeypatch.setattr(
        scene_module, "strip_segments", lambda leds: worked_out.append(1) or real(leds)
    )
    renderer = SceneRenderer(Scene())
    leds = a_map()

    for count in range(5):
        renderer.render(leds, [UnplacedView(9, [(0.5, 0.5)] * count)])

    assert len(worked_out) == 1
    assert f"{map_path(0)}/normals" in renderer._paths
