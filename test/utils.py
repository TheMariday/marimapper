import os
from pathlib import Path


def get_test_dir(path: str) -> Path:

    this_path = os.path.dirname(os.path.abspath(__file__))
    return Path(this_path) / path


# What the tests read their sample scans with. These were the V3 command
# line's; the app reads scans its own way (ui/imports.py), so they live with
# the tests that still need them.


# The 2D maps of the 9-point box, as committed beside the renders they were
# detected from. test_capture_sequence checks detection still produces them.
SCANS = "MariMapper-Test-Data/9_point_box"


def get_all_2d_led_maps(directory: Path) -> list:
    """Every led_map_2d_*.csv in a directory, one view per file, in name order."""
    from marimapper.file_tools import load_detections

    points = []
    maps = sorted(Path(directory).glob("led_map_2d_*.csv"))
    for view_id, path in enumerate(maps):
        detections = load_detections(path, view_id)
        if detections is not None:
            points.extend(detections)
    return points


def get_led(leds: list, led_id: int):
    """The LED with this id, or None."""
    for led in leds:
        if led.led_id == led_id:
            return led
    return None


def get_leds_with_views(leds: list, view_ids) -> list:
    return [led for led in leds if led.view_id in view_ids]
