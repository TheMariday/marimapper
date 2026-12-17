"""Handing a project to a browser in the formats other things read.

An export is a copy of the project in someone else's shape, so what matters
is that the shape is right, that it is named something the other thing will
recognise, and that asking for one with nothing to say fails loudly rather
than handing over an empty file.
"""

import io
import json
import zipfile
from types import SimpleNamespace

import pytest

from marimapper.led import LedMap
from marimapper.ui import exports
from marimapper.ui.state import Detection, MMState, Scan


def a_state(*detections_per_scan) -> MMState:
    state = MMState()
    state.name = "proj"
    state.scans = [
        Scan(view_id=index, detections=list(detections))
        for index, detections in enumerate(detections_per_scan)
    ]
    return state


def placed(led_id: int, x, y, z) -> LedMap:
    """A map of one LED, facing +z."""
    return LedMap.of({led_id: (x, y, z)}, normals={led_id: (0.0, 0.0, 1.0)})


def unzipped(download) -> dict:
    """What is in the archive, by name."""
    with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
        return {name: archive.read(name).decode() for name in archive.namelist()}


# ------------------------------------------------------------------ 2D scans


def test_the_scans_arrive_as_one_archive():
    """A browser takes one file at a time, and a project has many 2D maps."""
    state = a_state([Detection(0, 0.1, 0.2)], [Detection(1, 0.3, 0.4)])

    download = exports.scans_2d(state)

    assert download.filename == "led_maps_2d.zip"
    assert sorted(unzipped(download)) == [
        "led_map_2d_0.csv",
        "led_map_2d_1.csv",
    ]


def test_a_scan_s_file_says_when_it_was_taken_and_what_it_swept():
    scan = Scan(view_id=3, label="26 Nov 10:49:56", scan_range="0-127")

    assert exports.scan_filename(scan) == "led_map_2d_26-Nov-10-49-56_0-127.csv"


def test_a_scan_with_no_name_or_range_falls_back_to_its_number():
    assert exports.scan_filename(Scan(view_id=3)) == "led_map_2d_3.csv"


def test_two_scans_named_alike_both_arrive():
    """Zipped under one name, the second would hide the first."""
    state = a_state([Detection(0, 0.1, 0.2)], [Detection(0, 0.3, 0.4)])
    for scan in state.scans:
        scan.label, scan.scan_range = "26 Nov 10:49:56", "0-9"

    assert sorted(unzipped(exports.scans_2d(state))) == [
        "led_map_2d_26-Nov-10-49-56_0-9.csv",
        "led_map_2d_26-Nov-10-49-56_0-9_1.csv",
    ]


def test_a_scan_is_written_as_index_u_v():
    state = a_state([Detection(4, 0.25, 0.5)])

    contents = unzipped(exports.scans_2d(state))["led_map_2d_0.csv"]

    assert contents.splitlines() == ["index,u,v", "4,0.250000,0.500000"]


def test_a_switched_off_scan_is_not_written():
    state = a_state([Detection(0, 0.1, 0.2)], [Detection(1, 0.3, 0.4)])
    state.scans[0].enabled = False

    assert list(unzipped(exports.scans_2d(state))) == ["led_map_2d_1.csv"]


def test_exporting_scans_with_none_to_export_says_so():
    with pytest.raises(exports.NothingToExport):
        exports.scans_2d(MMState())


# -------------------------------------------------------------------- 3D map


def test_the_3d_map_is_written_with_its_headings():
    download = exports.map_3d(placed(0, 1.0, 2.0, 3.0))

    lines = download.content.decode().splitlines()
    assert download.filename == "led_map_3d.csv"
    assert lines[0] == "index,x,y,z,xn,yn,zn,error"
    assert lines[1].startswith("0,1.000000,2.000000,3.000000")


def test_exporting_a_map_that_was_never_reconstructed_says_so():
    with pytest.raises(exports.NothingToExport):
        exports.map_3d(LedMap.empty())


# --------------------------------------------- a driver's own map, generally


def test_a_driver_is_handed_plain_positions_of_placed_leds():
    """Plain numbers: a driver need know nothing about marimapper's LEDs."""
    positions = exports.map_positions(placed(3, 1.0, 2.0, 3.0))

    assert positions == {3: (1.0, 2.0, 3.0)}
    assert [type(axis) for axis in positions[3]] == [float, float, float]


def test_a_driver_download_is_the_drivers_file():
    from marimapper.backends import backend_utils

    spec = backend_utils.BY_NAME["Pixelblaze"]

    download = exports.driver_download(spec, placed(0, 1.0, 2.0, 3.0))

    assert download.filename == "pixelblaze_map.json"
    # turned to the Pixelblaze's z-up axes
    assert json.loads(download.content) == [[1.0, -3.0, 2.0]]


def test_a_driver_download_with_nothing_placed_says_so():
    from marimapper.backends import backend_utils

    with pytest.raises(exports.NothingToExport):
        exports.driver_download(backend_utils.BY_NAME["Pixelblaze"], LedMap.empty())


# --------------------------------------------------- the Pixelblaze's map


def test_an_led_that_was_never_placed_still_gets_a_slot():
    """A pixelblaze map is read by index, so a gap would shift every LED after it."""
    from marimapper.backends.pixelblaze import coordinates

    assert coordinates({0: (1.0, 1.0, 1.0), 3: (4.0, 4.0, 4.0)}) == [
        [1.0, -1.0, 1.0],
        [2.5, -2.5, 2.5],
        [2.5, -2.5, 2.5],
        [4.0, -4.0, 4.0],
    ]


def test_the_map_runs_to_the_end_of_the_strip():
    """The LEDs past the last one reconstructed are on the strip all the same."""
    from marimapper.backends.pixelblaze import coordinates

    assert coordinates({0: (1.0, 1.0, 1.0)}, 4) == [
        [1.0, -1.0, 1.0],
        [1.0, -1.0, 1.0],
        [1.0, -1.0, 1.0],
        [1.0, -1.0, 1.0],
    ]


def test_a_strip_shorter_than_the_reconstruction_does_not_truncate_it():
    """Whatever the strip is said to be, every placed LED keeps its slot."""
    from marimapper.backends.pixelblaze import coordinates

    found = coordinates({5: (1.0, 1.0, 1.0)}, 2)

    assert len(found) == 6
    assert found[5] == [1.0, -1.0, 1.0]


def test_the_pixelblaze_map_stands_up_the_way_a_pixelblaze_expects():
    import numpy as np

    from marimapper.backends.pixelblaze import coordinates

    up, towards_camera = (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)
    assert coordinates({0: up, 1: towards_camera, 2: (1.0, 2.0, 3.0)}) == [
        [0.0, 0.0, 1.0],  # up is +z
        [0.0, -1.0, 0.0],  # towards the camera is -y
        [1.0, -3.0, 2.0],
    ]
    # a turn keeps handedness: x cross y is still z
    x, y, z = (np.array(coordinates({0: axis})[0]) for axis in np.eye(3))
    assert np.allclose(np.cross(x, y), z)


def test_the_pixelblaze_file_is_json_a_pixelblaze_would_accept():
    """Positions are often numpy scalars, which json cannot write without help."""
    import numpy as np

    from marimapper.backends.pixelblaze import Backend

    filename, content = Backend.download_map({0: tuple(np.array([1.0, 2.0, 3.0]))})

    assert filename == "pixelblaze_map.json"
    for coordinate in json.loads(content):
        assert [type(axis) for axis in coordinate] == [float, float, float]


def test_upload_and_download_are_the_same_map():
    """One coordinates() for both, so the file and the upload cannot differ."""
    from marimapper.backends.pixelblaze import Backend

    sent = []
    driver = Backend.__new__(Backend)  # no controller: nothing to connect to
    # a strip as long as the map, as the file has no strip to pad to
    driver.pb = SimpleNamespace(
        _open=lambda: None,
        setSendPreviewFrames=lambda _on: None,
        getPixelCount=lambda: 2,
    )
    driver.set_map_coordinates = sent.append
    positions = {1: (1.0, 2.0, 3.0)}

    driver.upload_map(positions)

    _, content = Backend.download_map(positions)
    assert sent == [json.loads(content)]


def test_a_kind_nobody_offers_is_said_so():
    import pytest

    from marimapper.ui import exports
    from marimapper.ui.state import MMState

    with pytest.raises(exports.NoSuchExport):
        exports.build("a format from the future", MMState(), LedMap.empty())


def test_build_picks_the_builder_the_button_names():
    from marimapper.ui import exports
    from marimapper.ui.state import Detection, MMState, Scan

    state = MMState()
    state.scans = [Scan(view_id=0, detections=[Detection(0, 0.5, 0.5)])]

    download = exports.build(exports.SCANS_2D, state, LedMap.empty())

    assert download.filename == exports.SCANS_ARCHIVE
