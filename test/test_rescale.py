import numpy as np

from marimapper.led import LED3D, View, get_all_views, recenter, rescale


def test_rescale_basic():

    led_0 = LED3D(0)
    led_1 = LED3D(1)
    led_2 = LED3D(2)

    led_0.point.position[0] = 0
    led_1.point.position[0] = 2
    led_2.point.position[0] = 4

    scale = rescale([led_0, led_1, led_2])

    assert scale == 0.5

    assert led_0.point.position[0] == 0
    assert led_1.point.position[0] == 1
    assert led_2.point.position[0] == 2


# ------------------------------- the cameras move with the LEDs, once each


class Camera(View):
    """A view, built so a test can say which one it is."""

    def __init__(self, view_id, position):
        super().__init__(view_id, np.array(position, dtype=float), (1.0, 0, 0, 0))


def a_strip(spacing, cameras):
    """LEDs along x, every one of them seen by all of these cameras."""
    leds = []
    for index in range(5):
        led = LED3D(index)
        led.point.position[0] = index * spacing
        led.views = list(cameras)
        leds.append(led)
    return leds


def test_a_camera_moves_once_however_many_leds_saw_it():
    """Walking led.views scales a camera once per LED that references it.

    On a real strip that is hundreds of times, and the position overflows
    to infinity. Every camera in the 3D scene went with it.
    """
    camera = Camera(0, [0.0, 0.0, 10.0])
    leds = a_strip(spacing=2.0, cameras=[camera])

    scale = rescale(leds)

    assert scale == 0.5
    assert list(camera.position) == [0.0, 0.0, 5.0]


def test_every_camera_moves_and_none_twice():
    cameras = [Camera(i, [float(i), 0.0, 10.0]) for i in range(3)]
    leds = a_strip(spacing=2.0, cameras=cameras)

    rescale(leds)

    assert [list(c.position) for c in cameras] == [
        [0.0, 0.0, 5.0],
        [0.5, 0.0, 5.0],
        [1.0, 0.0, 5.0],
    ]


def test_recentering_moves_a_camera_once_too():
    camera = Camera(0, [0.0, 0.0, 10.0])
    leds = a_strip(spacing=1.0, cameras=[camera])  # centre is x=2

    recenter(leds)

    assert list(camera.position) == [-2.0, 0.0, 10.0]


def test_a_shared_camera_is_one_object_not_a_copy():
    """The fix rests on this: if they were copies, scaling each would be fine
    and the LEDs would disagree about where the camera was."""
    camera = Camera(0, [0.0, 0.0, 10.0])
    leds = a_strip(spacing=2.0, cameras=[camera])

    assert len({id(view) for led in leds for view in led.views}) == 1
    assert len(get_all_views(leds)) == 1
