import numpy as np
import pytest
import viser.transforms

from marimapper.led import MAX_STRIP_DISTANCE, LedMap, View, facing
from marimapper.scene import (
    PARKED_ROOT,
    UnplacedView,
    strip_segments,
)


def at(*leds) -> LedMap:
    """A map of (led id, position) pairs."""
    return LedMap.of(dict(leds))


def test_consecutive_leds_are_joined():
    leds = at((0, (0, 0, 0)), (1, (1, 0, 0)), (2, (2, 0, 0)))

    assert strip_segments(leds).tolist() == [[0, 1], [1, 2]]


def test_a_gap_in_led_ids_is_not_joined():
    leds = at((0, (0, 0, 0)), (5, (1, 0, 0)))

    assert len(strip_segments(leds)) == 0


def test_neighbours_too_far_apart_are_not_joined():
    # LEDs are rescaled to sit 1.0 apart, so this is a jump across the model
    leds = at((0, (0, 0, 0)), (1, (MAX_STRIP_DISTANCE + 0.1, 0, 0)))

    assert len(strip_segments(leds)) == 0


def a_run(first_id, count, step, start=(0.0, 0.0, 0.0), way=(1.0, 0.0, 0.0)):
    """count LEDs from first_id, step apart from start, this way."""
    return [
        (first_id + i, tuple(np.array(start) + i * step * np.array(way)))
        for i in range(count)
    ]


def joined_ids(leds: LedMap) -> set:
    """(id, next id) for each pair joined."""
    return {
        (int(leds.ids[a]), int(leds.ids[b])) for a, b in strip_segments(leds).tolist()
    }


def test_a_sparser_strip_is_joined_by_its_own_spacing():
    """Twice the spacing of the rest: further apart than the map's own
    strips ever are, but next to each other for that strip."""
    leds = at(
        *a_run(0, 60, 1.0),
        *a_run(100, 30, 2.0, start=(0.0, 50.0, 0.0), way=(0.0, 1.0, 0.0)),
    )

    assert {(i, i + 1) for i in range(100, 129)} <= joined_ids(leds)


def test_a_jump_in_a_denser_strip_is_not_joined():
    """Five of its own spacings: closer than the rest of the map's LEDs are
    to each other, but still a jump for this strip."""
    leds = at(*a_run(0, 30, 0.25), *a_run(30, 30, 0.25, start=(8.5, 0.0, 0.0)))

    joined = joined_ids(leds)
    assert (29, 30) not in joined
    assert (28, 29) in joined and (30, 31) in joined


def test_with_too_few_neighbours_nearby_a_step_is_judged_against_1():
    """Judged against what few steps there are, a run of jumps would look
    like a strip of them."""
    leds = at(*a_run(0, 4, MAX_STRIP_DISTANCE + 0.1))

    assert len(strip_segments(leds)) == 0


def test_segments_index_the_led_list_not_led_ids():
    # led_ids need not start at zero or match list positions
    leds = at((7, (0, 0, 0)), (8, (1, 0, 0)))

    assert strip_segments(leds).tolist() == [[0, 1]]


def test_no_leds_gives_an_empty_segment_array():
    segments = strip_segments(LedMap.empty())

    assert len(segments) == 0
    assert segments.shape == (0, 2)


def test_a_map_keeps_each_camera_it_placed_once():
    first = View(0, np.zeros(3))
    second = View(1, np.ones(3))

    led_map = LedMap.of(
        {0: (0, 0, 0), 1: (1, 0, 0)},
        [first, second],
        seen_from={0: (0, 1), 1: (0,)},
    )

    assert list(led_map.cameras) == [0, 1]


def test_no_leds_means_no_cameras():
    assert LedMap.empty().cameras == {}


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
    from marimapper.led import LED2D
    from marimapper.scene import dot_positions, image_plane

    seen = (0.8, 0.3)
    led = LED2D(0, 0, *seen)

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


def test_a_scan_turned_off_takes_its_camera_with_it():
    """The map still has it until it is rebuilt; the outline alone was left."""
    made = drawn_with({})

    assert not [path for path in made if "/views/" in path]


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

    def __init__(
        self, name, position=(0.0, 0.0, 0.0), wxyz=(1.0, 0.0, 0.0, 0.0), scale=1.0, **k
    ):
        self.name = name
        self.scale = scale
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

    def configure_default_lights(self, enabled=True, **k):
        self.default_lights = enabled

    def configure_environment_map(self, hdri="warehouse", **k):
        self.environment_map = hdri

    def add_light_ambient(self, name, **k):
        self.ambient = k

    def add_frame(self, name, **k):
        frame = Frame(name, **k)
        if name == "/origin":
            self.origin = frame
        else:
            self.paths.append(name)
            self.made[name] = k
        return frame

    def add_grid(self, name, **k):
        self.grid = Frame(name)
        return self.grid

    def add_image(self, name, image, **k):
        self.logo = Frame(name, **k)
        self.logo.image = image
        return self.logo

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

    def add_batched_meshes_simple(self, name, **k):
        self.paths.append(name)
        self.made[name] = k

    def add_line_segments(self, name, **k):
        self.paths.append(name)
        self.made[name] = k

    def add_mesh_simple(self, name, **k):
        self.paths.append(name)
        self.made[name] = k

    def add_label(self, name, text, **k):
        self.paths.append(name)
        self.made[name] = {"text": text, **k}

    def remove_by_name(self, name):
        self.removed.append(name)


def a_map(camera_at=(0.0, 0.0, 0.0)):
    """One LED, seen by the camera of scan 3."""
    return LedMap.of(
        {0: (0.0, 0.0, 0.0)},
        [View(3, np.array(camera_at, dtype=float))],
        seen_from={0: (3,)},
    )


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


def test_clearing_forgets_the_way_anyone_had_turned_it():
    from marimapper.scene import SceneRenderer

    scene = Scene()
    renderer = SceneRenderer(scene)
    renderer.render(a_map())

    renderer.clear()

    assert scene.gizmos[0].removed is True
    assert renderer.gizmo(0) is not scene.gizmos[0], "it kept the old handle"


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

    def add_batched_meshes_simple(self, name, **k):
        self.sent.append(name)
        super().add_batched_meshes_simple(name, **k)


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
    renderer.render(LedMap.empty(), parked)
    renderer.render(LedMap.empty(), [])
    scene.sent.clear()

    renderer.render(LedMap.empty(), parked)

    frame = f"{PARKED_ROOT}/unplaced/9"
    assert scene.sent == [f"{frame}/camera", f"{frame}/dots"]


# ------------------------------------------------- a camera's colour and place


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

    moved = a_map(camera_at=(1.0, 2.0, 3.0))
    renderer.render(moved, seen=seen)

    assert "/map/0/views/3/camera" not in scene.sent
    assert ("position", (1.0, 2.0, 3.0)) in frames["/map/0/views/3"].moves


# ------------------------------------------------ what the View folder hides


def two_leds_seen_by_scan_3():
    """Two LEDs next to each other, so there is a strip between them."""
    return LedMap.of(
        {0: (0.0, 0.0, 0.0), 1: (0.1, 0.0, 0.0)},
        [View(3, np.zeros(3))],
        seen_from={0: (3,), 1: (3,)},
    )


def rendered(shown, unplaced=(), disabled=()):
    """A scene drawn once with everything, then again as `shown` says."""
    from marimapper.scene import SceneRenderer, Shown

    scene = Scene()
    renderer = SceneRenderer(scene)
    seen = {3: UnplacedView(3, [(0.25, 0.5)], label="from the left")}
    for each in (Shown(), shown):
        renderer.render(
            two_leds_seen_by_scan_3(),
            seen=seen,
            unplaced=unplaced,
            disabled=disabled,
            shown=each,
        )
    return scene


def test_cameras_off_takes_every_camera_down_placed_or_parked():
    from marimapper.scene import Shown

    scene = rendered(
        Shown(cameras=False),
        unplaced=[UnplacedView(5, [(0.5, 0.5)], label="lost")],
        disabled=[UnplacedView(6, [(0.5, 0.5)], label="off", disabled=True)],
    )

    for camera in ("/map/0/views/3", "/parked/unplaced/5", "/parked/disabled/6"):
        assert f"{camera}/camera" in scene.removed
        assert f"{camera}/dots" in scene.removed
        assert f"{camera}/name" in scene.removed
    assert "/map/0/leds" not in scene.removed, "the LEDs are not a camera"


def test_strips_off_leave_the_leds():
    from marimapper.scene import Shown

    scene = rendered(Shown(strips=False))

    assert sorted(scene.removed) == ["/map/0/strip-backs", "/map/0/strips"]


def test_floor_grid_off_hides_the_grid_the_origin_and_the_logo():
    from marimapper.scene import Shown

    scene = rendered(Shown(floor_grid=False))

    assert scene.grid.visible is False
    assert scene.origin.visible is False
    assert scene.logo.visible is False
    assert scene.removed == [], "hidden, not taken down"


def test_camera_scale_scales_each_cameras_frame_and_spaces_the_row():
    from marimapper.scene import FRUSTUM_SCALE, PARKED_ROOT, SceneRenderer, Shown

    scene = Scene()
    renderer = SceneRenderer(scene)
    parked = [UnplacedView(5), UnplacedView(6)]
    renderer.render(LedMap.empty(), unplaced=parked)
    before = renderer._frames[f"{PARKED_ROOT}/unplaced/6"].position[0]

    renderer.render(LedMap.empty(), unplaced=parked, shown=Shown(camera_scale=2.0))

    camera = scene.made[f"{PARKED_ROOT}/unplaced/5/camera"]
    assert camera["scale"] == pytest.approx(2.0 * FRUSTUM_SCALE)
    first = renderer._frames[f"{PARKED_ROOT}/unplaced/5"].position[0]
    after = renderer._frames[f"{PARKED_ROOT}/unplaced/6"].position[0]
    assert after - first > before - first, "bigger cameras, further apart"


@pytest.mark.parametrize("typed", [0.0, -1.0, 0.05])
def test_a_camera_scale_of_nothing_still_draws_the_parked_row(typed):
    """Typing 0.1 into the slider's box sends 0 first: that used to divide by zero."""
    from marimapper.scene import CAMERA_SCALES, SceneRenderer, Shown

    scene = Scene()
    renderer = SceneRenderer(scene)
    shown = Shown(camera_scale=typed, label_scale=0.0)

    renderer.render(LedMap.empty(), unplaced=[UnplacedView(5)], shown=shown)

    assert shown.camera_scale == CAMERA_SCALES[0]
    assert shown.label_scale > 0
    assert "/parked/unplaced/5/camera" in scene.made


def radii_drawn(scene) -> np.ndarray:
    """Each LED's sphere's radius: one sphere, scaled for each LED."""
    drawn = scene.made["/map/0/leds"]
    vertices = np.asarray(drawn["vertices"])
    return np.linalg.norm(vertices, axis=1).max() * np.asarray(drawn["batched_scales"])


def radius_drawn(scene) -> float:
    """The first LED's sphere's radius."""
    return float(radii_drawn(scene)[0])


def a_dense_run_beside_a_sparse_one() -> LedMap:
    """Ten LEDs 1 apart, then ten a quarter of that apart: a tractor had a
    run four times denser than the rest."""
    sparse = {i: (float(i), 0.0, 0.0) for i in range(10)}
    dense = {100 + i: (20.0 + 0.25 * i, 0.0, 0.0) for i in range(10)}
    return add_orientations_facing(LedMap.of({**sparse, **dense}), (0.0, 0.0, 1.0))


def test_each_led_is_as_big_as_the_spacing_nearby_says():
    from marimapper.scene import LED_SIZE, SceneRenderer

    scene = Scene()
    SceneRenderer(scene).render(a_dense_run_beside_a_sparse_one())

    radii = radii_drawn(scene)
    assert np.allclose(radii[:10], LED_SIZE / 2)
    assert np.allclose(radii[10:], LED_SIZE / 2 / 4), "a quarter on the denser"


def test_an_led_with_few_neighbours_nearby_is_sized_by_the_map_s_spacing():
    """Judged by its one pair, an LED whose next is on the strip after, 12
    away, was drawn 12 times too big."""
    from marimapper.scene import LED_SIZE, SceneRenderer

    run = {i: (float(i), 0.0, 0.0) for i in range(20)}
    jump = {100: (0.0, 5.0, 0.0), 101: (12.0, 5.0, 0.0)}
    led_map = add_orientations_facing(LedMap.of({**run, **jump}), (0.0, 0.0, 1.0))
    scene = Scene()
    SceneRenderer(scene).render(led_map)

    assert np.allclose(radii_drawn(scene), LED_SIZE / 2)


def test_each_strip_is_as_wide_as_the_spacing_nearby_says():
    from marimapper.scene import STRIP_SIZE, TUBE_SIDES, SceneRenderer

    scene = Scene()
    SceneRenderer(scene).render(a_dense_run_beside_a_sparse_one())

    rings = np.asarray(scene.made["/map/0/strips"]["vertices"]).reshape(
        -1, 2 * TUBE_SIDES, 3
    )
    widths = np.ptp(rings[:, :, 1], axis=1)
    sparse = rings[:, 0, 0] < 15
    assert np.allclose(widths[sparse], STRIP_SIZE)
    assert np.allclose(widths[~sparse], STRIP_SIZE / 4)


def test_a_normal_is_as_long_as_the_spacing_nearby_says():
    from marimapper.scene import NORMAL_LENGTH, SceneRenderer, Shown

    scene = Scene()
    SceneRenderer(scene).render(
        a_dense_run_beside_a_sparse_one(), shown=Shown(normals=True)
    )

    points = np.asarray(scene.made["/map/0/normals"]["points"])
    lengths = np.linalg.norm(points[:, 1] - points[:, 0], axis=1)
    assert np.allclose(lengths[:10], NORMAL_LENGTH)
    assert np.allclose(lengths[10:], NORMAL_LENGTH / 4)


def test_each_led_is_a_sphere_its_colour_in_front_and_dark_behind():
    from marimapper import tone
    from marimapper.scene import BACK_SHADE, LED_SIZE, SceneRenderer

    scene = Scene()
    leds = LedMap.of({0: (0.0, 0.0, 0.0), 1: (1.0, 0.0, 0.0)})
    SceneRenderer(scene).render(leds)
    front, back = scene.made["/map/0/leds"], scene.made["/map/0/led-backs"]

    assert np.isclose(radius_drawn(scene), LED_SIZE / 2)
    for drawn in (front, back):
        vertices = np.asarray(drawn["vertices"])
        assert np.allclose(np.linalg.norm(vertices, axis=1), 0.5), "round, 1 across"
        assert np.allclose(drawn["batched_positions"], leds.positions)
        assert len(drawn["batched_wxyzs"]) == 2
    # sent so they show as the palette's colours once viser has lit them
    assert np.array_equal(front["batched_colors"], tone.shown_as(leds.colors()))
    back_wanted = np.round(leds.colors() * BACK_SHADE).astype(np.uint8)
    assert np.array_equal(back["batched_colors"], tone.shown_as(back_wanted))


def test_a_sphere_s_halves_make_one_sphere_facing_out_front_and_back():
    from marimapper.scene import SPHERE

    (front, front_faces), (back, back_faces) = SPHERE
    for vertices, faces, side in ((front, front_faces, 1), (back, back_faces, -1)):
        centres = np.asarray(vertices)[np.asarray(faces)].mean(axis=1)
        assert (np.sign(centres[:, 2]) == side).all(), "each half on its side"
        normals = outward(vertices, faces)
        assert (np.einsum("ij,ij->i", normals, centres) > 0).all(), "facing out"
    assert len(front_faces) == len(back_faces), "split at the equator"


def test_each_led_s_sphere_faces_the_way_the_led_does():
    from marimapper.scene import SceneRenderer

    scene = Scene()
    leds = LedMap.of({0: (0.0, 0.0, 0.0)}, normals={0: (0.0, 1.0, 0.0)})
    SceneRenderer(scene).render(leds)

    wxyz = scene.made["/map/0/leds"]["batched_wxyzs"][0]
    turned = viser.transforms.SO3(wxyz).as_matrix()
    assert np.allclose(turned @ [0.0, 0.0, 1.0], [0.0, 1.0, 0.0])


def test_each_normal_is_a_line_the_way_its_led_faces():
    from marimapper.scene import NORMAL_LENGTH, SceneRenderer, Shown

    scene = Scene()
    leds = LedMap.of({0: (0.0, 0.0, 0.0)}, normals={0: (0.0, 1.0, 0.0)})
    SceneRenderer(scene).render(leds, shown=Shown(normals=True, normal_scale=2.0))

    ((start, end),) = scene.made["/map/0/normals"]["points"]
    assert np.allclose(start, 0.0)
    assert np.allclose(end, [0.0, 2 * NORMAL_LENGTH, 0.0])


def test_normals_off_take_the_lines_down():
    from marimapper.scene import SceneRenderer, Shown

    scene = Scene()
    renderer = SceneRenderer(scene)
    leds = LedMap.of({0: (0.0, 0.0, 0.0)}, normals={0: (0.0, 1.0, 0.0)})
    renderer.render(leds, shown=Shown(normals=True))
    renderer.render(leds, shown=Shown(normals=False))

    assert "/map/0/normals" in scene.removed


@pytest.mark.parametrize("asked, held", [(0.0, 0.25), (1.5, 1.5), (99.0, 4.0)])
def test_normal_size_is_held_in_range(asked, held):
    from marimapper.scene import Shown

    assert Shown(normal_scale=asked).normal_scale == held


def outward(vertices, faces) -> np.ndarray:
    """Each face's unit normal, by its winding."""
    corners = np.asarray(vertices)[np.asarray(faces)]
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    return normals / np.linalg.norm(normals, axis=1)[:, None]


def halves_facing(halves, way) -> bool:
    """Whether a tube's front half faces this way and its back half away,
    each face wound outward from the tube's run along it."""
    (vertices, front), (_, back) = halves
    way = np.asarray(way, dtype=float)
    return bool(
        (outward(vertices, front) @ way > 1e-6).all()
        and (outward(vertices, back) @ way < -1e-6).all()
    )


def a_strip(normal=(0.0, 0.0, 1.0)) -> LedMap:
    return add_orientations_facing(
        LedMap.of({i: (float(i), 0.0, 0.0) for i in range(6)}), normal
    )


def add_orientations_facing(led_map: LedMap, normal) -> LedMap:
    """Every LED along x, facing this way."""
    from marimapper.led import facing

    turned = np.array([facing(normal, (1.0, 0.0, 0.0))] * len(led_map))
    return led_map.changed(orientations=turned)


@pytest.mark.parametrize("normal", [(0.0, 0.0, 1.0), (0.0, 1.0, 0.0), (0.0, 0.0, -1.0)])
def test_a_strip_is_a_tube_its_front_half_facing_as_its_leds_do(normal):
    from marimapper.scene import STRIP_SIZE, SceneRenderer

    scene = Scene()
    SceneRenderer(scene).render(a_strip(normal))
    front, back = scene.made["/map/0/strips"], scene.made["/map/0/strip-backs"]

    halves = ((front["vertices"], front["faces"]), (back["vertices"], back["faces"]))
    assert halves_facing(halves, normal)
    vertices = np.asarray(front["vertices"])
    width = np.ptp(vertices @ np.cross(normal, [1.0, 0, 0]))
    assert np.isclose(width, STRIP_SIZE)
    # every face outward from the strip's line, along x
    for drawn in (front, back):
        corners = np.asarray(drawn["vertices"])[np.asarray(drawn["faces"])]
        off_line = corners.mean(axis=1) * [0.0, 1.0, 1.0]
        normals = outward(drawn["vertices"], drawn["faces"])
        assert (np.einsum("ij,ij->i", normals, off_line) > 0).all()


def test_a_tube_runs_from_each_led_s_centre_to_the_next():
    """Not stopped short: an LED's sphere covers where the tubes meet."""
    from marimapper.scene import tube

    led_map = a_strip()
    (vertices, _), _ = tube(led_map, strip_segments(led_map), 0.2)

    along = vertices[:, 0]
    assert np.allclose(along, np.round(along)), "each ring at an LED's centre"
    assert along.min() == 0 and along.max() == 5


def test_a_tube_does_not_twist_where_its_leds_lie_flipped():
    """Two LEDs facing the same way but lying opposite ways along the strip
    turned it through itself between them."""
    from marimapper.scene import tube

    led_map = a_strip()
    turned = led_map.orientations.copy()
    turned[3, :, :2] *= -1  # along and across both reversed: still facing +z
    halves = tube(led_map.changed(orientations=turned), np.array([[2, 3]]), 1)

    assert halves_facing(halves, [0.0, 0.0, 1.0])


def test_a_tube_between_leds_with_no_orientation_faces_up():
    from marimapper.scene import tube

    led_map = LedMap.of({0: (0.0, 0.0, 0.0), 1: (1.0, 0.0, 0.0)})
    halves = tube(led_map, np.array([[0, 1]]), 1)

    assert halves_facing(halves, [0.0, 1.0, 0.0])


def test_a_tube_straight_up_with_no_orientation_still_shows():
    from marimapper.scene import tube

    led_map = LedMap.of({0: (0.0, 0.0, 0.0), 1: (0.0, 1.0, 0.0)})
    (vertices, front), _ = tube(led_map, np.array([[0, 1]]), 1)

    assert np.isfinite(vertices).all()
    assert np.isclose(np.ptp(vertices[:, 0]), 1.0), "round, as wide as asked"


def test_the_spheres_are_lit_flat_and_offline():
    """Ambient light alone shades every face alike; the default lights and
    environment map would fetch a lighting image from the web."""
    from marimapper.scene import AMBIENT_LIGHT, SceneRenderer

    scene = Scene()
    SceneRenderer(scene)

    assert scene.default_lights is False
    assert scene.environment_map is None
    assert scene.ambient["intensity"] == AMBIENT_LIGHT


def test_strips_are_worked_out_once_for_each_map(monkeypatch):
    """A slider dragged redraws the map at every step: judging each step
    against the spacing nearby again each time would slow it down."""
    from marimapper import led
    from marimapper.scene import SceneRenderer, Shown

    worked_out = []
    local_spacing = led.local_spacing

    def counted(led_map, *args, **kwargs):
        worked_out.append(led_map)
        return local_spacing(led_map, *args, **kwargs)

    monkeypatch.setattr(led, "local_spacing", counted)
    renderer = SceneRenderer(Scene())
    leds = a_map()

    renderer.render(leds)
    renderer.render(leds, shown=Shown(led_size=0.6))
    renderer.render(leds, shown=Shown(cameras=False))
    assert len(worked_out) == 1

    renderer.render(a_map())
    assert len(worked_out) == 2, "a new map is worked out again"


def test_a_map_s_strips_come_with_it_from_the_solver(monkeypatch):
    """The solver works the strips out to orient the LEDs: pickled back to
    the UI, the map brings them, and the 3D view doesn't work them out again."""
    import pickle

    from marimapper import led

    leds = at((0, (0, 0, 0)), (1, (1, 0, 0)), (2, (2, 0, 0)), (3, (9, 0, 0)))
    worked_out = leds.strip_pairs

    def refused(*args, **kwargs):
        raise AssertionError("worked out again")

    monkeypatch.setattr(led, "local_spacing", refused)
    arrived = pickle.loads(pickle.dumps(leds))

    assert strip_segments(arrived).tolist() == [[0, 1], [1, 2]]
    assert arrived.strip_pairs.tolist() == worked_out.tolist()


def test_a_strip_is_as_wide_whatever_the_led_size():
    from marimapper.scene import STRIP_SIZE, SceneRenderer, Shown

    scene = Scene()
    SceneRenderer(scene).render(a_strip(), shown=Shown(led_size=0.6))

    width = np.ptp(np.asarray(scene.made["/map/0/strips"]["vertices"])[:, 1])
    assert np.isclose(width, STRIP_SIZE) and STRIP_SIZE == 0.05


def test_a_tube_faces_its_leds_on_average_and_does_not_twist_with_each():
    """Each LED faces the cameras that saw it, which differ from one to the
    next: followed LED by LED, a straight strip twisted to and fro."""
    from marimapper.scene import tube

    led_map = a_strip()
    tilts = np.radians([25, -25, 25, -25, 25, -25])
    turned = np.array(
        [facing((0.0, np.sin(t), np.cos(t)), (1.0, 0.0, 0.0)) for t in tilts]
    )
    segments = strip_segments(led_map)
    (vertices, front), _ = tube(led_map.changed(orientations=turned), segments, 1)

    # the way each segment's front half faces: its faces' normals summed
    ways = outward(vertices, front).reshape(len(segments), -1, 3).sum(axis=1)
    ways /= np.linalg.norm(ways, axis=1)[:, None]
    twist = np.degrees(np.arccos(np.clip(ways @ [0.0, 0.0, 1.0], -1, 1)))
    assert twist.max() < 10, twist


def test_a_tube_runs_along_the_strip_where_an_led_was_seen_end_on():
    """An LED seen from straight along its strip lies along the map's x: the
    strip took that, across itself rather than along it."""
    from marimapper.scene import tube

    led_map = LedMap.of({i: (0.0, 0.0, float(i)) for i in range(4)})  # along z
    turned = np.array([facing((1.0, 0.0, 0.0), (0.0, 0.0, 1.0))] * 4)
    # facing x like the rest, but lying along y and across z
    turned[2] = np.column_stack([(0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)])
    halves = tube(led_map.changed(orientations=turned), strip_segments(led_map), 1)

    assert halves_facing(halves, [1.0, 0.0, 0.0])
    assert np.allclose(np.ptp(halves[0][0][:, 1]), 1.0), "as wide as asked"


def test_led_size_is_each_sphere_s_width_and_redraws_the_map():
    from marimapper.scene import LED_SIZE, SceneRenderer, Shown

    scene = Scene()
    renderer = SceneRenderer(scene)
    leds = a_map()
    renderer.render(leds)
    assert np.isclose(radius_drawn(scene) * 2, LED_SIZE)

    renderer.render(leds, shown=Shown(led_size=0.8))

    assert np.isclose(radius_drawn(scene) * 2, 0.8)


@pytest.mark.parametrize("asked, held", [(0.0, 0.1), (10.0, 1.2), (0.5, 0.5)])
def test_led_size_is_held_to_its_range(asked, held):
    from marimapper.scene import Shown

    assert Shown(led_size=asked).led_size == held
