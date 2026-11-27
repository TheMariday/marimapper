import numpy as np
import pytest

from marimapper.led import LED3D, View
from marimapper.scene import (
    MAX_STRIP_DISTANCE,
    PARKED_ROOT,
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


def test_a_detection_lands_on_the_camera_s_image_plane():
    from marimapper.scene import dot_positions, image_plane

    half_width, half_height, distance = image_plane()
    (dot,) = dot_positions([(1.0, 1.0)])

    assert dot == pytest.approx([half_width, half_height, distance])


def test_the_top_left_of_the_picture_is_the_top_left_of_the_plane():
    """A camera's +y is down the picture, the easy one to get upside down."""
    from marimapper.scene import dot_positions, image_plane

    half_width, half_height, _ = image_plane()
    (dot,) = dot_positions([(0.0, 0.0)])

    assert dot[:2] == pytest.approx([-half_width, -half_height])


def test_the_dots_and_the_reconstruction_agree():
    """The one that matters: the dots say what the model was told."""
    from marimapper.database_populator import ARBITRARY_SCALE, keypoints_by_view
    from marimapper.led import LED2D, Point2D
    from marimapper.scene import dot_positions, image_plane

    seen = (0.8, 0.3)
    led = LED2D(0, 0, Point2D(*seen))

    keypoint = keypoints_by_view([led], {0})[0][0] / ARBITRARY_SCALE
    half_width, half_height, _ = image_plane()
    (dot,) = dot_positions([seen])
    across = (dot[:2] / [half_width, half_height] + 1) / 2

    assert across == pytest.approx(keypoint, abs=1e-6)


def test_the_plane_is_where_viser_draws_it():
    """viser scales every frustum to one volume before its scale; a plane
    worked out as scale * tan(fov / 2) put the dots in front of the frustum."""
    from marimapper.scene import FRUSTUM_SCALE, image_plane

    half_width, half_height, distance = image_plane(60)

    assert half_width / distance == pytest.approx(np.tan(np.deg2rad(30)))
    assert half_width * half_height * distance / 3 == pytest.approx(FRUSTUM_SCALE**3)


def test_an_empty_scan_has_no_dots():
    from marimapper.scene import dot_positions

    assert dot_positions([]).shape == (0, 3)


def test_a_detection_outside_the_image_stays_on_the_plane():
    from marimapper.scene import dot_positions, image_plane

    half_width, half_height, _ = image_plane()
    dots = dot_positions([(-0.5, 2.0), (99.0, -99.0)])

    assert np.all(np.abs(dots[:, 0]) <= half_width + 1e-9)
    assert np.all(np.abs(dots[:, 1]) <= half_height + 1e-9)


def test_each_parked_camera_stands_beside_the_last():
    from marimapper.scene import row_position, row_spacing

    spacing = row_spacing()
    first, second = row_position(0, spacing), row_position(1, spacing)

    assert second[0] - first[0] == pytest.approx(spacing)
    assert first[1:] == second[1:]  # abreast, not nearer or higher


def test_the_row_stands_on_the_grid_s_edge_out_of_the_model_s_way():
    from marimapper.scene import GRID_SIZE, row_position, row_spacing

    spacing = row_spacing()
    x, y, z = row_position(0, spacing)

    assert z == GRID_SIZE / 2
    assert -GRID_SIZE / 2 < x - spacing / 2 + 1e-9, "off the grid's left"


def test_a_full_row_starts_another_behind_it():
    """Not further and further off to the side."""
    from marimapper.scene import GRID_SIZE, row_position, row_spacing

    spacing = row_spacing()
    per_row = int(GRID_SIZE // spacing)
    first, next_row = row_position(0, spacing), row_position(per_row, spacing)

    assert next_row[0] == first[0]
    assert next_row[2] == pytest.approx(first[2] + spacing)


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


def drawn_with(seen, leds=None):
    """Every node a render of one placed camera sends: {path: what it was given}."""
    from marimapper.scene import SceneRenderer

    scene = Scene()
    SceneRenderer(scene).render(a_map() if leds is None else leds, seen=seen)
    return scene.made


def test_a_placed_camera_is_drawn_with_its_dots_and_name():
    made = drawn_with({3: UnplacedView(3, [(0.25, 0.5)], label="from the left")})

    assert "/map/0/views/3/camera" in made, "the placed camera was not drawn"
    assert made["/map/0/views/3/camera"].get("image") is None, "a picture hides the map"
    assert len(made["/map/0/views/3/dots"]["points"]) == 1, "it lost its detections"
    assert made["/map/0/views/3/name"]["text"] == "from the left"


def test_a_camera_s_name_is_given_no_position():
    """viser's labels break the client given one; on the camera, it needs none."""
    made = drawn_with({3: UnplacedView(3, [], label="from the left")})

    assert "position" not in made["/map/0/views/3/name"]


def test_a_scan_turned_off_takes_its_camera_with_it():
    """The map still has it until it is rebuilt; the outline alone was left."""
    made = drawn_with({})

    assert not [path for path in made if "/views/" in path]


def test_the_starting_view_takes_in_the_whole_grid():
    """At viser's 75 degree field of view, in a window as narrow as it is tall."""
    from marimapper.scene import GRID_SIZE, START_LOOK_AT, START_POSITION

    position = np.array(START_POSITION)
    forward = np.array(START_LOOK_AT) - position
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, [0.0, 1.0, 0.0])
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)
    reach = np.tan(np.deg2rad(75) / 2)

    edge = GRID_SIZE / 2
    for x in (-edge, edge):
        for z in (-edge, edge):
            seen = np.array([x, 0.0, z]) - position
            depth = seen @ forward
            assert depth > 0, "behind the view"
            assert abs(seen @ right) / depth < reach, f"corner {x, z} off the side"
            assert abs(seen @ up) / depth < reach, (
                f"corner {x, z} off the top or bottom"
            )


def test_the_floor_is_laid_in_the_plane_the_scene_stands_on():
    from marimapper.scene import GRID_PLANE

    assert GRID_PLANE == "xz", "the scene is y-up, so the floor is xz"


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


class Frame:
    """A frame's handle: where it is, and every move it is given."""

    def __init__(self, name, position=(0.0, 0.0, 0.0), wxyz=(1.0, 0.0, 0.0, 0.0), **k):
        self.name = name
        self.moves = []
        self.__dict__["position"] = position
        self.__dict__["wxyz"] = wxyz

    def __setattr__(self, key, value):
        if key in ("position", "wxyz"):
            self.moves.append((key, value))
        super().__setattr__(key, value)


class Scene:
    """Enough viser to see what a render asks for."""

    def __init__(self):
        self.paths = []
        self.made = {}  # path -> what it was given
        self.gizmos = []
        self.removed = []

    def set_up_direction(self, _):
        pass

    def add_frame(self, name, **k):
        frame = Frame(name, **k)
        if name != "/origin":
            self.paths.append(name)
            self.made[name] = k
        return frame

    def add_grid(self, name, **k):
        pass

    def add_transform_controls(self, name, **k):
        gizmo = Gizmo(name, **k)
        self.gizmos.append(gizmo)
        return gizmo

    def add_camera_frustum(self, name, **k):
        self.paths.append(name)
        self.made[name] = k

    def add_point_cloud(self, name, **k):
        self.paths.append(name)
        self.made[name] = k

    def add_line_segments(self, name, **k):
        self.paths.append(name)

    def add_label(self, name, text, **k):
        self.paths.append(name)
        self.made[name] = {"text": text, **k}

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
    owned = [path for path in scene.paths if not path.startswith(PARKED_ROOT)]
    assert owned, "nothing was drawn"
    for path in owned:
        assert path.startswith(root + "/"), f"{path} would not move with the map"


def test_parked_cameras_stay_put_when_the_map_is_moved():
    """Unplaced and turned off, they are not part of the map."""
    from marimapper.scene import SceneRenderer, map_path

    scene = Scene()
    SceneRenderer(scene).render(
        a_map(),
        unplaced=[UnplacedView(9, [(0.5, 0.5)])],
        disabled=[UnplacedView(8, [(0.5, 0.5)], disabled=True)],
    )

    parked = [path for path in scene.paths if path.startswith(PARKED_ROOT + "/")]
    assert {"/parked/unplaced/9/camera", "/parked/disabled/8/camera"} <= set(parked)
    assert not [path for path in parked if path.startswith(map_path(0))]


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
    from marimapper.scene import SceneRenderer

    scene = Counting()
    renderer = SceneRenderer(scene)
    leds = a_map()
    renderer.render(leds, [UnplacedView(8, [(0.1, 0.1)]), UnplacedView(9, [])])
    scene.sent.clear()

    renderer.render(
        leds, [UnplacedView(8, [(0.1, 0.1)]), UnplacedView(9, [(0.5, 0.5)])]
    )

    assert scene.sent == [f"{PARKED_ROOT}/unplaced/9/dots"], "only its dots"


def test_a_camera_s_dots_and_name_go_before_it_does():
    """Children first: the camera's going takes them anyway, and then they
    would be removed twice."""
    from marimapper.scene import SceneRenderer

    scene = Scene()
    renderer = SceneRenderer(scene)
    renderer.render([], [UnplacedView(9, [(0.5, 0.5)], label="a")])

    renderer.render([], [])

    frame = f"{PARKED_ROOT}/unplaced/9"
    assert scene.removed[-1] == frame
    assert set(scene.removed[:-1]) == {
        f"{frame}/camera",
        f"{frame}/dots",
        f"{frame}/name",
    }


def test_a_new_reconstruction_resends_the_map():
    from marimapper.scene import SceneRenderer, map_path

    scene = Counting()
    renderer = SceneRenderer(scene)
    renderer.render(a_map())
    scene.sent.clear()

    renderer.render(a_map())  # a new list, as every reconstruction is

    assert f"{map_path(0)}/leds" in scene.sent


def test_a_node_taken_away_and_brought_back_is_sent_again():
    from marimapper.scene import SceneRenderer

    scene = Counting()
    renderer = SceneRenderer(scene)
    parked = [UnplacedView(9, [(0.5, 0.5)])]
    renderer.render([], parked)
    renderer.render([], [])
    scene.sent.clear()

    renderer.render([], parked)

    frame = f"{PARKED_ROOT}/unplaced/9"
    assert scene.sent == [f"{frame}/camera", f"{frame}/dots"]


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


# ------------------------------------------------- a camera's colour and place


def colours_drawn(**render) -> dict:
    """{camera path: its colour} for one render."""
    from marimapper.scene import SceneRenderer

    scene = Scene()
    SceneRenderer(scene).render(**render)
    return {
        path: made["color"]
        for path, made in scene.made.items()
        if path.endswith("/camera")
    }


def test_each_kind_of_camera_has_its_own_colour():
    from marimapper.palette import GOOD_OVERLAP
    from marimapper.scene import (
        DISABLED_COLOR,
        PLACED_COLOR,
        POOR_OVERLAP_COLOR,
        UNPLACEABLE_COLOR,
    )

    # just enough overlap to be placed, and one short
    colours = colours_drawn(
        leds=a_map(),
        seen={3: UnplacedView(3)},
        unplaced=[
            UnplacedView(9, overlap=GOOD_OVERLAP),
            UnplacedView(7, overlap=GOOD_OVERLAP - 1),
        ],
        disabled=[UnplacedView(8, disabled=True)],
    )

    assert colours == {
        "/map/0/views/3/camera": PLACED_COLOR,
        "/parked/unplaced/9/camera": UNPLACEABLE_COLOR,
        "/parked/unplaced/7/camera": POOR_OVERLAP_COLOR,
        "/parked/disabled/8/camera": DISABLED_COLOR,
    }
    assert len(set(colours.values())) == 4


def thicknesses_drawn(**render) -> dict:
    from marimapper.scene import SceneRenderer

    scene = Scene()
    SceneRenderer(scene).render(**render)
    return {
        path: made["thickness"]
        for path, made in scene.made.items()
        if path.endswith("/camera")
    }


def test_the_scan_running_is_drawn_bold_placed_or_not():
    from marimapper import palette

    drawn = thicknesses_drawn(
        leds=a_map(),
        seen={3: UnplacedView(3, active=True)},
        unplaced=[UnplacedView(9)],
    )

    assert drawn == {
        "/map/0/views/3/camera": palette.ACTIVE_CAMERA_LINE,
        "/parked/unplaced/9/camera": palette.CAMERA_LINE,
    }


def test_a_camera_s_dots_take_the_colours_given():
    from marimapper.scene import SceneRenderer

    scene = Scene()
    colours = np.array([[1, 2, 3], [4, 5, 6]], dtype=np.uint8)
    SceneRenderer(scene).render(
        [], unplaced=[UnplacedView(9, [(0.1, 0.1), (0.2, 0.2)], dot_colors=colours)]
    )

    drawn = scene.made["/parked/unplaced/9/dots"]["colors"]
    assert np.array_equal(drawn, colours)


def test_scans_turned_off_park_along_the_grid_s_left_edge():
    from marimapper.scene import GRID_SIZE, row_spacing, side_position

    spacing = row_spacing()
    x, y, z = side_position(0, spacing)

    assert x == -GRID_SIZE / 2
    assert -GRID_SIZE / 2 < z < GRID_SIZE / 2


def test_a_camera_parked_at_the_side_looks_in_at_the_model_upright():
    from marimapper.scene import SIDE_ROTATION

    rotation = rotation_of(SIDE_ROTATION)

    assert np.allclose(rotation @ [0.0, 0.0, 1.0], [1.0, 0.0, 0.0])  # facing in
    assert np.allclose(rotation @ [0.0, 1.0, 0.0], [0.0, -1.0, 0.0])  # image down
    assert np.isclose(np.linalg.det(rotation), 1.0)


def test_a_camera_is_made_inside_a_frame_already_in_place():
    """viser makes a node and then sends where it goes: made in place, a
    camera showed at its parent's origin for a moment before snapping there."""
    from marimapper.scene import ROW_ROTATION, SceneRenderer, row_position, row_spacing

    scene = Scene()
    SceneRenderer(scene).render([], unplaced=[UnplacedView(9, [(0.5, 0.5)])])

    frame = "/parked/unplaced/9"
    assert scene.paths.index(frame) < scene.paths.index(f"{frame}/camera")
    assert scene.made[frame]["position"] == row_position(0, row_spacing())
    assert scene.made[frame]["wxyz"] == ROW_ROTATION
    assert "position" not in scene.made[f"{frame}/camera"], (
        "the camera sits at its frame"
    )


def test_a_camera_the_map_moves_is_moved_not_made_again():
    from marimapper.scene import SceneRenderer

    scene = Counting()
    frames = {}
    real = scene.add_frame

    def add_frame(name, **k):
        frames[name] = real(name, **k)
        return frames[name]

    scene.add_frame = add_frame
    renderer = SceneRenderer(scene)
    seen = {3: UnplacedView(3)}
    renderer.render(a_map(), seen=seen)
    scene.sent.clear()

    moved = a_map()
    moved[0].views = [View(3, np.array([1.0, 2.0, 3.0]), (1.0, 0.0, 0.0, 0.0))]
    renderer.render(moved, seen=seen)

    assert "/map/0/views/3/camera" not in scene.sent
    assert ("position", (1.0, 2.0, 3.0)) in frames["/map/0/views/3"].moves


# ---------------------------------------------- shadows: top, front or side


class RecordingScene:
    """Notes what is added and removed, by name."""

    def __init__(self):
        self.nodes = {}
        self.removed = []

    def __getattr__(self, name):
        if not name.startswith("add_"):
            raise AttributeError(name)

        def add(path, **kwargs):
            self.nodes[path] = (name, kwargs)

        return add

    def remove_by_name(self, path):
        self.removed.append(path)
        self.nodes.pop(path, None)


def renderer():
    from marimapper.scene import SceneRenderer

    renderer = SceneRenderer.__new__(SceneRenderer)
    renderer._scene = RecordingScene()
    renderer._shadow_root = None
    renderer._shadows_held = None
    renderer._shadow_nodes = set()
    renderer._drawn = {}
    return renderer


def a_strip():
    return [led_at(0, (1, 2, 3)), led_at(1, (2, 2, 3)), led_at(2, (2, 3, 3))]


def test_each_shadow_flattens_its_own_axis():
    from marimapper.projection import flattened_axis
    from marimapper.scene import WALLS, flattened, shadow_levels

    points = np.array([[1.0, 2, 3], [2, 3, 4]])
    levels = shadow_levels(points)

    for view, wall in WALLS.items():
        axis = flattened_axis(view)
        flat = flattened(points, axis, levels[wall])
        assert np.all(flat[:, axis] == levels[wall])
        others = [a for a in range(3) if a != axis]
        assert np.array_equal(flat[:, others], points[:, others])


def test_walls_and_floor_stand_clear_of_the_map():
    from marimapper.scene import SHADOW_MARGIN, shadow_levels

    levels = shadow_levels(np.array([[1.0, 2, 3], [2, 3, 4]]))

    assert levels["back"] == pytest.approx(3 - SHADOW_MARGIN)
    assert levels["side"] == pytest.approx(1 - SHADOW_MARGIN)
    assert levels["floor"] == pytest.approx(2 - SHADOW_MARGIN)


def test_the_floor_moves_smoothly_as_the_map_crosses_y_0():
    # it used to jump from the floor grid to a margin below the map
    from marimapper.scene import shadow_levels

    just_above = shadow_levels(np.array([[0.0, 0.001, 0], [0, 3, 0]]))["floor"]
    just_below = shadow_levels(np.array([[0.0, -0.001, 0], [0, 3, 0]]))["floor"]

    assert just_above - just_below == pytest.approx(0.002)


@pytest.mark.parametrize("wall", ["floor", "back", "side"])
def test_a_shadow_is_never_cut_to_the_floor_grid(wall):
    """A map far bigger than the floor grid, dragged well away from the
    origin: each wall's grid still covers its whole shadow."""
    from marimapper.scene import GRID_SIZE, WALLS, flattened, shadow_levels, wall_grid
    from marimapper.projection import flattened_axis

    points = np.array([[100.0, 0, -80], [100 + 3 * GRID_SIZE, 50, -80 + 2 * GRID_SIZE]])
    levels = shadow_levels(points)
    view = next(v for v, w in WALLS.items() if w == wall)
    flat = flattened(points, flattened_axis(view), levels[wall])

    plane, width, height, centre = wall_grid(points, levels, wall)
    first, second = ("xyz".index(plane[0]), "xyz".index(plane[1]))
    for axis, size in ((first, width), (second, height)):
        assert flat[:, axis].min() >= centre[axis] - size / 2
        assert flat[:, axis].max() <= centre[axis] + size / 2


def test_shadow_grids_do_not_fade_out():
    from marimapper.scene import SHADOW_ROOT

    shadows = renderer()
    shadows.render_shadows(a_strip(), view="z")

    _, grid = shadows._scene.nodes[f"{SHADOW_ROOT}/back/grid"]
    assert grid["fade_distance"] >= 1000


def test_the_walls_meet_in_a_corner():
    from marimapper.scene import shadow_levels, wall_grid

    points = np.array([[1.0, 2, 3], [2, 3, 4]])
    levels = shadow_levels(points)
    _, back_width, back_height, back_centre = wall_grid(points, levels, "back")
    _, side_width, _, side_centre = wall_grid(points, levels, "side")

    # the back wall's left edge is the side wall, its bottom the floor
    assert back_centre[0] - back_width / 2 == pytest.approx(levels["side"])
    assert back_centre[1] - back_height / 2 == pytest.approx(levels["floor"])
    assert side_centre[2] - side_width / 2 == pytest.approx(levels["back"])


def test_shadows_follow_the_handle():
    from marimapper.scene import world_positions

    turned = world_positions(
        [[1.0, 0, 0]], position=(0, 0, 5), wxyz=(np.sqrt(0.5), 0, np.sqrt(0.5), 0)
    )

    # a quarter turn about y takes +x to -z, then it is moved 5 along z
    assert turned[0] == pytest.approx([0, 0, 4])


def test_only_the_chosen_shadow_is_drawn():
    from marimapper.scene import SHADOW_ROOT

    shadows = renderer()
    shadows.render_shadows(a_strip(), view="z")

    assert set(shadows._scene.nodes) == {
        f"{SHADOW_ROOT}/back/leds",
        f"{SHADOW_ROOT}/back/strips",
        f"{SHADOW_ROOT}/back/grid",
    }


def test_choosing_another_view_moves_the_shadow():
    from marimapper.scene import SHADOW_ROOT

    shadows = renderer()
    shadows.render_shadows(a_strip(), view="z")
    shadows.render_shadows(a_strip(), view="x")

    assert f"{SHADOW_ROOT}/side/leds" in shadows._scene.nodes
    assert f"{SHADOW_ROOT}/back/leds" not in shadows._scene.nodes


def test_none_chosen_takes_the_shadow_away():
    shadows = renderer()
    shadows.render_shadows(a_strip(), view="z")
    shadows.render_shadows(a_strip(), view="none")

    assert shadows._scene.nodes == {}


def test_an_unchanged_map_is_not_sent_again():
    from marimapper.ui.transform import Transform

    shadows = renderer()
    leds = a_strip()
    shadows.render_shadows(leds, Transform())
    shadows._scene.nodes.clear()

    shadows.render_shadows(leds, Transform())
    assert shadows._scene.nodes == {}

    shadows.render_shadows(leds, Transform(position=(1, 0, 0)))
    assert shadows._scene.nodes != {}


def test_a_view_chosen_again_is_drawn_again():
    # taken down when another was chosen, so it must not be thought still there
    from marimapper.scene import SHADOW_ROOT

    shadows = renderer()
    leds = a_strip()
    shadows.render_shadows(leds, view="z")
    shadows.render_shadows(leds, view="none")
    shadows.render_shadows(leds, view="z")

    assert f"{SHADOW_ROOT}/back/leds" in shadows._scene.nodes


def test_an_led_never_placed_casts_no_shadow():
    from marimapper.scene import SHADOW_ROOT
    from marimapper.led import LED3D

    shadows = renderer()
    shadows.render_shadows([led_at(0, (1, 2, 3)), LED3D(1)])

    _, drawn = shadows._scene.nodes[f"{SHADOW_ROOT}/floor/leds"]
    assert len(drawn["points"]) == 1
