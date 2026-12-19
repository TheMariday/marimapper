from pathlib import Path

import numpy as np

from marimapper.sfm import sfm
from utils import (
    SCANS,
    get_all_2d_led_maps,
    get_leds_with_views,
    get_project_2d_led_maps,
    get_test_dir,
)


def positions_by_id(led_map) -> dict:
    """led id -> where the map put it."""
    return dict(zip(led_map.ids.tolist(), led_map.positions, strict=True))


def check_dimensions(map_3d, max_error):
    cube_sides = []
    position = positions_by_id(map_3d)

    for start, end in (
        [2, 0],
        [4, 6],
        [18, 16],
        [20, 22],
        [4, 2],
        [20, 18],
        [6, 0],
        [22, 16],
        [16, 0],
        [18, 2],
        [20, 4],
        [22, 6],
    ):
        cube_sides.append(position[start] - position[end])

    cube_side_lengths = [np.linalg.norm(v) for v in cube_sides]

    cube_side_length_avg = np.average(cube_side_lengths)

    cube_side_deviation = [
        length / cube_side_length_avg for length in cube_side_lengths
    ]

    assert max(cube_side_deviation) < 1 + max_error
    assert min(cube_side_deviation) > 1 - max_error


def test_reconstruction():
    maps = get_all_2d_led_maps(get_test_dir(SCANS))

    map_3d = sfm(maps)

    assert len(map_3d) == 21

    check_dimensions(
        map_3d,
        max_error=0.01,
    )


def test_sparse_reconstruction():
    maps = get_all_2d_led_maps(get_test_dir(SCANS))

    maps_sparse = get_leds_with_views(maps, [1, 3, 5, 7])

    map_3d = sfm(maps_sparse)

    assert len(map_3d) == 21

    check_dimensions(
        map_3d,
        max_error=0.03,
    )


# two views is the least colmap can place anything from (issue #79)
def test_2_track_reconstruction():
    leds = get_all_2d_led_maps(get_test_dir(SCANS))
    leds_2_track = get_leds_with_views(leds, [1, 2])

    map_3d = sfm(leds_2_track)

    assert len(map_3d) == 15


def test_invalid_reconstruction_views():
    leds = get_all_2d_led_maps(get_test_dir(SCANS))

    leds_invalid = get_leds_with_views(leds, [0, 4, 8])

    map_3d = sfm(leds_invalid)

    assert len(map_3d) == 0


def test_reconstruct_follows_the_2d_set_it_is_given():
    from marimapper.workers.sfm_process import reconstruct

    maps = get_all_2d_led_maps(get_test_dir(SCANS))
    views = {led.view_id for led in maps}

    # dropping a view is just a different input, not a different code path:
    # this is what lets the UI delete or disable a scan and re-run
    fewer = reconstruct([led for led in maps if led.view_id != min(views)])

    assert len(fewer)
    assert min(views) not in fewer.cameras


def test_reconstruct_gives_every_led_a_unit_normal():
    from marimapper.workers.sfm_process import reconstruct
    import numpy as np

    leds = reconstruct(get_all_2d_led_maps(get_test_dir(SCANS)))

    lengths = [
        np.linalg.norm(normal)
        for normal, seen in zip(leds.normals, leds.seen_from, strict=True)
        if seen
    ]
    assert lengths
    assert all(abs(length - 1.0) < 1e-6 for length in lengths)


def test_view_ids_survive_reconstruction():
    from marimapper.workers.sfm_process import reconstruct

    maps = get_all_2d_led_maps(get_test_dir(SCANS))
    expected = sorted({led.view_id for led in maps})

    leds = reconstruct(maps)

    assert sorted(leds.cameras) == expected


def test_view_ids_survive_a_gap_in_the_scans():
    from marimapper.workers.sfm_process import reconstruct

    maps = [led for led in get_all_2d_led_maps(get_test_dir(SCANS)) if led.view_id != 3]
    expected = sorted({led.view_id for led in maps})

    leds = reconstruct(maps)

    assert sorted(leds.cameras) == expected


def test_the_field_of_view_reaches_the_reconstruction():
    from marimapper.workers.sfm_process import reconstruct

    maps = get_all_2d_led_maps(get_test_dir(SCANS))

    assert len(reconstruct(maps, camera_fov=55))


# ------------------------------- where the cameras ended up, not just the LEDs


def reconstructed_and_scaled(directory=SCANS):
    """What the UI actually shows: a map that has been rescaled and centred."""
    from marimapper.led import recenter, rescale

    return recenter(rescale(sfm(get_all_2d_led_maps(get_test_dir(directory)))))


def test_the_cameras_survive_being_rescaled():
    """They were shared between LEDs and scaled once per LED referencing them,
    which on a real strip reaches infinity by about the hundredth."""
    views = reconstructed_and_scaled().cameras.values()

    assert views, "nothing was placed"
    for view in views:
        assert np.all(np.isfinite(view.position)), (
            f"view {view.view_id} is {view.position}"
        )


def test_the_cameras_end_up_near_what_they_were_looking_at():
    """A camera a thousand strip-lengths away is a camera that was scaled twice."""
    leds = reconstructed_and_scaled()
    views = leds.cameras.values()
    spread = np.ptp(leds.positions, axis=0)

    for view in views:
        distance = np.linalg.norm(view.position)
        assert distance < 10 * np.max(spread), (
            f"view {view.view_id} is {distance:.1f} away from a model "
            f"{np.max(spread):.1f} across"
        )


def test_every_camera_is_filed_under_its_own_scan():
    cameras = reconstructed_and_scaled().cameras

    assert all(view.view_id == view_id for view_id, view in cameras.items())


def test_the_map_comes_out_the_right_way_up():
    """The scene is y up; colmap's world is y down the first camera's image.

    A camera held level has the top of its picture pointing up, so in a map
    that is the right way up, image-up -- a camera's own -y -- points +y.
    """
    import viser.transforms as viser_transforms

    for view in reconstructed_and_scaled().cameras.values():
        image_up = viser_transforms.SO3(np.asarray(view.rotation)).apply(
            np.array([0.0, -1.0, 0.0])
        )
        assert image_up[1] > 0, f"view {view.view_id} is upside down: {image_up}"


# the highbeam example: 8 real scans, as a V4 project
HIGHBEAM = Path(__file__).parent.parent / "docs" / "examples" / "highbeam.marimapper"


def best_fit(target: np.ndarray, source: np.ndarray) -> tuple:
    """The scale and rotation taking source onto target, and how far off it is.

    The rotation may be a mirror: its determinant says which. The residual is
    a fraction of the target's size.
    """
    target, source = target - target.mean(0), source - source.mean(0)
    u, s, vt = np.linalg.svd(source.T @ target)
    rotation = (u @ vt).T
    scale = s.sum() / (source**2).sum()
    error = np.sqrt((((scale * source @ rotation.T) - target) ** 2).sum(1).mean())
    return rotation, error / np.sqrt((target**2).sum(1).mean())


# -------------------------------------------------- normals, on a known shape


# how far either side of straight on a camera still sees an LED
SEEN_WITHIN = np.radians(60)


def a_cylinder_seen_from_all_round(seen_within=SEEN_WITHIN):
    """64 LEDs wound four times round a cylinder (y is up), and 8 cameras on a
    ring around it. Each LED is seen by the cameras it faces."""
    from marimapper.led import LedMap, View

    angles = [2 * np.pi * i / 8 for i in range(8)]
    views = [
        View(i, np.array([6 * np.cos(a), 0.0, 6 * np.sin(a)]))
        for i, a in enumerate(angles)
    ]

    positions, seen_from = {}, {}
    for led_id in range(64):
        angle = 2 * np.pi * led_id / 16
        positions[led_id] = (np.cos(angle), -1 + 2 * led_id / 63, np.sin(angle))
        seen_from[led_id] = tuple(
            view.view_id
            for view, a in zip(views, angles, strict=True)
            if abs((a - angle + np.pi) % (2 * np.pi) - np.pi) <= seen_within
        )
    return LedMap.of(positions, views, seen_from=seen_from)


def angles_from_the_surface(led_map) -> list:
    """Degrees between each LED's normal and the cylinder's outward normal."""
    angles = []
    for (x, _y, z), normal in zip(led_map.positions, led_map.normals, strict=True):
        outward = np.array([x, 0.0, z]) / np.hypot(x, z)
        cosine = np.clip(np.dot(normal, outward), -1, 1)
        angles.append(np.degrees(np.arccos(cosine)))
    return angles


def test_every_normal_on_a_cylinder_points_out_of_it():
    from marimapper.orientation import add_orientations

    leds = add_orientations(a_cylinder_seen_from_all_round())

    assert max(angles_from_the_surface(leds)) < 45


def test_the_same_scans_give_the_same_map_every_time():
    """Bench steps R1 and T2: unseeded, colmap's random sampling moved LEDs by
    up to half a unit between rebuilds of the same scans with OPENCV."""
    leds_2d = get_project_2d_led_maps(HIGHBEAM)

    first, second = (
        positions_by_id(sfm(leds_2d, camera_model="OPENCV")) for _ in range(2)
    )

    assert first.keys() == second.keys()
    assert all(np.array_equal(first[i], second[i]) for i in first)


# ------------------------------------- the map holds still as scans are added


def highbeam_scans(count: int) -> list:
    """The example's first `count` scans, rebuilt as the app does."""
    from marimapper.workers.sfm_process import reconstruct

    leds = [led for led in get_project_2d_led_maps(HIGHBEAM) if led.view_id < count]
    return reconstruct(leds, interpolation_max_fill=0)


def test_adding_a_scan_does_not_turn_the_map():
    """colmap orients a map by the scan it starts from. A seventh scan made it
    start from another, and the whole map turned 137 degrees, taking any turn
    set with the handle wrong with it."""
    before, after = highbeam_scans(6), highbeam_scans(7)
    six, seven = positions_by_id(before), positions_by_id(after)
    shared = sorted(set(six) & set(seven))

    rotation, _error = best_fit(
        np.array([six[i] for i in shared]), np.array([seven[i] for i in shared])
    )
    turned = np.degrees(np.arccos(np.clip((np.trace(rotation) - 1) / 2, -1, 1)))

    assert turned < 2, f"the map turned {turned:.0f} degrees"


def test_the_first_scan_s_camera_always_faces_the_same_way():
    """It stands where colmap puts the camera it starts from, whichever it was."""
    from marimapper.model import UPRIGHT

    first = highbeam_scans(7).cameras[0]

    assert first.view_id == 0
    assert np.allclose(np.abs(first.rotation), np.abs(UPRIGHT.wxyz), atol=1e-9)


def test_every_placed_scan_says_how_far_off_its_leds_land():
    """On the example, every scan's LEDs land within 0.1% of the frame's
    width of where it saw them; a knocked camera is several times that."""
    cameras = highbeam_scans(8).cameras

    assert len(cameras) == 8
    for view in cameras.values():
        assert view.error is not None
        assert 0 < view.error < 0.001, f"scan {view.view_id}: {view.error:.3%}"


def test_a_scan_knocked_halfway_through_stands_out():
    from marimapper.led import LED2D
    from marimapper.ui.scan_list import POOR
    from marimapper.workers.sfm_process import reconstruct

    leds = get_project_2d_led_maps(HIGHBEAM)
    seen = sorted(led.led_id for led in leds if led.view_id == 3)
    half = seen[len(seen) // 2]
    knocked = [
        (
            LED2D(led.led_id, led.view_id, led.u + 0.01, led.v)
            if led.view_id == 3 and led.led_id >= half
            else led
        )
        for led in leds
    ]
    errors = {v: c.error for v, c in reconstruct(knocked).cameras.items()}

    others = sorted(e for v, e in errors.items() if v != 3)
    assert errors[3] > POOR * others[len(others) // 2]


def colmap_map(tmp_path):
    """A real map colmap made from the test scans, in tmp_path/"0"."""
    import pycolmap

    from marimapper.database_populator import populate_database
    from marimapper.sfm import mapping_options

    populate_database(tmp_path / "db.db", get_all_2d_led_maps(get_test_dir(SCANS)))
    pycolmap.incremental_mapping(
        database_path=tmp_path / "db.db",
        image_path=tmp_path,
        output_path=tmp_path,
        options=mapping_options(),
    )
    return pycolmap.Reconstruction(str(tmp_path / "0"))


def test_the_map_placing_the_most_views_is_kept_whatever_its_folder(tmp_path):
    from marimapper.model import largest_map

    whole = colmap_map(tmp_path)
    assert whole.num_reg_images() > 2

    # colmap's "0" is a two-view scrap, the whole map is in "1"
    (tmp_path / "1").mkdir()
    whole.write(str(tmp_path / "1"))
    for image_id in sorted(whole.reg_image_ids())[2:]:
        whole.deregister_image(image_id)
    whole.write(str(tmp_path / "0"))

    assert largest_map(tmp_path) == tmp_path / "1"


def test_no_map_is_none(tmp_path):
    from marimapper.model import largest_map

    (tmp_path / "0").mkdir()  # colmap made the folder but placed nothing

    assert largest_map(tmp_path) is None
