"""Detection on rendered frames, checked against the maps committed with them.

The 9-point box was rendered from nine cameras, one frame per LED. Finding
the LED in each frame has to give back the 2D maps committed beside the
renders -- which the reconstruction tests read as their sample scans.
"""

import pytest

from marimapper.camera import Camera
from marimapper.detector import find_led
from marimapper.file_tools import leds_2d_csv, load_detections
from marimapper.led import LED2D
from utils import SCANS, get_test_dir


def detected(view_index: int) -> list:
    cam = Camera(get_test_dir(f"{SCANS}/cam_{view_index}/capture_%04d.png"))
    leds = []
    for led_id in range(24):
        point = find_led(cam, display=False)
        if point:
            leds.append(LED2D(led_id, 0, point.u, point.v))
    return leds


@pytest.mark.parametrize("view_index", range(9))
def test_detection_gives_back_the_committed_map(view_index):
    committed = get_test_dir(f"{SCANS}/led_map_2d_{view_index:04}.csv")

    found = leds_2d_csv(detected(view_index))

    assert found == committed.read_text().replace("\r\n", "\n").strip()


@pytest.mark.parametrize("view_index", range(9))
def test_each_view_sees_the_leds_it_should(view_index):
    leds = load_detections(
        get_test_dir(f"{SCANS}/led_map_2d_{view_index:04}.csv"), view_index
    )

    # straight on, the front nine; at an angle, fifteen of them
    assert len(leds) == (9 if view_index in [0, 4, 8] else 15)
