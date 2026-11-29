import numpy as np

from marimapper.led import LedMap, View, recenter, rescale


def a_strip(spacing, cameras=()):
    """Five LEDs along x, every one seen by all of these cameras."""
    return LedMap.of(
        {index: (index * spacing, 0, 0) for index in range(5)},
        cameras,
        seen_from={index: tuple(c.view_id for c in cameras) for index in range(5)},
    )


def camera(view_id, position) -> View:
    return View(view_id, np.array(position, dtype=float))


def test_neighbours_end_up_one_apart():
    led_map = rescale(LedMap.of({0: (0, 0, 0), 1: (2, 0, 0), 2: (4, 0, 0)}))

    assert list(led_map.positions[:, 0]) == [0, 1, 2]


def test_every_camera_moves_with_the_map_once():
    """Moved once per LED that saw it, a camera reached infinity on a real
    strip; every camera in the 3D scene went with it."""
    cameras = [camera(i, [float(i), 0.0, 10.0]) for i in range(3)]

    led_map = rescale(a_strip(spacing=2.0, cameras=cameras))

    assert [list(view.position) for view in led_map.cameras.values()] == [
        [0.0, 0.0, 5.0],
        [0.5, 0.0, 5.0],
        [1.0, 0.0, 5.0],
    ]


def test_recentering_moves_the_cameras_too():
    led_map = recenter(a_strip(spacing=1.0, cameras=[camera(0, [0.0, 0.0, 10.0])]))

    assert list(led_map.positions[:, 0]) == [-2, -1, 0, 1, 2]
    assert list(led_map.cameras[0].position) == [-2.0, 0.0, 10.0]


def test_the_map_it_was_made_from_is_left_alone():
    before = a_strip(spacing=2.0, cameras=[camera(0, [0.0, 0.0, 10.0])])

    rescale(before)
    recenter(before)

    assert list(before.positions[:, 0]) == [0, 2, 4, 6, 8]
    assert list(before.cameras[0].position) == [0.0, 0.0, 10.0]
