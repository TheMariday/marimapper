import os
from pathlib import Path

TEST_DATA = "MariMapper-Test-Data"
TEST_DATA_DIR = Path(__file__).resolve().parent / TEST_DATA

# said when the test data submodule was never checked out
TEST_DATA_MISSING = (
    f"test data submodule {TEST_DATA} is not checked out. Clone with "
    "--recursive, or run: git submodule update --init"
)


def test_data_present() -> bool:
    """An unfetched submodule is an empty folder, or none at all."""
    return (TEST_DATA_DIR / "9_point_box").is_dir()


def get_test_dir(path: str) -> Path:
    """A path under test/. One into the test data submodule skips the test
    when the submodule was never fetched, rather than failing it."""
    if Path(path).parts[:1] == (TEST_DATA,) and not test_data_present():
        import pytest

        pytest.skip(TEST_DATA_MISSING)

    this_path = os.path.dirname(os.path.abspath(__file__))
    return Path(this_path) / path


# What the tests read their sample scans with. These were the V3 command
# line's; the app reads scans its own way (ui/projects.py), so they live with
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


def get_project_2d_led_maps(path: Path) -> list:
    """The detections of every enabled scan in a .marimapper project, read as
    the app reads them."""
    import json

    from marimapper.ui import scans
    from marimapper.ui.state import MMState

    state = MMState()
    state.load_json(json.loads(Path(path).read_text()))
    return scans.leds_2d(state)


def get_led(leds: list, led_id: int):
    """The LED with this id, or None."""
    for led in leds:
        if led.led_id == led_id:
            return led
    return None


def get_leds_with_views(leds: list, view_ids) -> list:
    return [led for led in leds if led.view_id in view_ids]
