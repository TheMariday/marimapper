"""Reading someone else's 2D maps in, which is the inverse of exporting."""

import pytest

from marimapper.ui import projects as imports


def a_map(path, rows):
    path.write_text("\n".join(["index,u,v"] + rows))
    return path


# ------------------------------------------------------- which view is which


def test_views_are_numbered_in_order_whatever_the_files_are_called(tmp_path):
    a_map(tmp_path / "led_map_2d_5.csv", ["0,0.1,0.1"])
    a_map(tmp_path / "led_map_2d_9.csv", ["1,0.2,0.2"])

    found = imports.scans_from(tmp_path)

    assert [scan.view_id for scan in found] == [0, 1]


def test_v3_maps_are_read_in_number_order_not_text_order(tmp_path):
    for number in (10, 2, 1):
        a_map(tmp_path / f"led_map_2d_{number}.csv", [f"{number},0.1,0.1"])

    found = imports.scans_from(tmp_path)

    assert [scan.detections[0].led_id for scan in found] == [1, 2, 10]


def test_a_file_that_is_not_a_map_leaves_no_gap(tmp_path):
    a_map(tmp_path / "a.csv", ["0,0.1,0.1"])
    a_map(tmp_path / "b.csv", [])  # a header and nothing under it
    a_map(tmp_path / "c.csv", ["1,0.2,0.2"])

    found = imports.scans_from(tmp_path)

    assert [scan.view_id for scan in found] == [0, 1]


# ------------------------------------------------- what the scan says it saw


def test_the_range_spans_what_it_saw(tmp_path):
    """An imported scan has no record of what it set out to find, so the
    most its strip can honestly claim is first-seen to last-seen."""
    a_map(tmp_path / "led_map_2d_0.csv", ["4,0.1,0.1", "9,0.2,0.2", "20,0.3,0.3"])

    (scan,) = imports.scans_from(tmp_path)

    assert scan.scan_range == "4-20"


def test_gaps_inside_the_span_really_were_missed(tmp_path):
    from marimapper.ui import ranges

    a_map(tmp_path / "led_map_2d_0.csv", ["0,0.1,0.1", "3,0.2,0.2"])

    (scan,) = imports.scans_from(tmp_path)
    asked = ranges.parse(scan.scan_range)
    seen = {d.led_id for d in scan.detections}

    assert asked == [0, 1, 2, 3]
    assert sorted(set(asked) - seen) == [1, 2]


def test_a_scan_is_named_for_when_its_file_was_written(tmp_path):
    """Like any other scan, by when it was taken, not by its filename."""
    import os
    import time

    from marimapper.ui import scans

    path = a_map(tmp_path / "front wall.csv", ["0,0.1,0.1"])
    taken = time.mktime((2026, 3, 14, 9, 26, 53, 0, 0, -1))
    os.utime(path, (taken, taken))

    (scan,) = imports.scans_from(tmp_path)

    assert scan.label == scans.named_at(taken) == "14 Mar 09:26:53"


def test_files_written_together_are_named_a_second_apart(tmp_path):
    """Copied or checked out at once, they share a time, and would share a name."""
    import os
    import time

    taken = time.mktime((2026, 3, 14, 9, 26, 53, 0, 0, -1))
    for index in range(3):
        path = a_map(tmp_path / f"led_map_2d_{index}.csv", [f"{index},0.1,0.1"])
        os.utime(path, (taken, taken))

    found = imports.scans_from(tmp_path)

    assert [scan.label for scan in found] == [
        "14 Mar 09:26:53",
        "14 Mar 09:26:54",
        "14 Mar 09:26:55",
    ]


def test_files_written_apart_keep_their_own_times(tmp_path):
    import os
    import time

    from marimapper.ui import scans

    times = [time.mktime((2026, 3, 14, 9, minute, 0, 0, 0, -1)) for minute in (1, 5)]
    for index, taken in enumerate(times):
        path = a_map(tmp_path / f"led_map_2d_{index}.csv", [f"{index},0.1,0.1"])
        os.utime(path, (taken, taken))

    found = imports.scans_from(tmp_path)

    assert [scan.label for scan in found] == [scans.named_at(t) for t in times]


def test_the_detections_come_through_as_they_were(tmp_path):
    a_map(tmp_path / "led_map_2d_0.csv", ["7,0.25,0.75"])

    (scan,) = imports.scans_from(tmp_path)

    assert [(d.led_id, d.u, d.v) for d in scan.detections] == [(7, 0.25, 0.75)]


# ------------------------------------------------------- when there is none


def test_a_directory_that_is_not_one_says_so(tmp_path):
    with pytest.raises(imports.NothingToImport, match="not a directory"):
        imports.scans_from(tmp_path / "nowhere")


def test_a_directory_with_no_maps_says_so(tmp_path):
    (tmp_path / "notes.txt").write_text("nothing to see")

    with pytest.raises(imports.NothingToImport, match="No 2D maps"):
        imports.scans_from(tmp_path)


def test_a_csv_that_is_not_one_of_ours_is_passed_over(tmp_path):
    (tmp_path / "shopping.csv").write_text("eggs,milk\n1,2")
    a_map(tmp_path / "led_map_2d_0.csv", ["0,0.1,0.1"])

    found = imports.scans_from(tmp_path)

    assert len(found) == 1


def test_an_empty_scan_claims_no_range(tmp_path):
    assert imports.span([]) == ""


# --------------------------------------------------------- the real thing


def test_the_highbeam_maps_read_as_eight_scans():
    from utils import get_test_dir

    found = imports.scans_from(get_test_dir("MariMapper-Test-Data/highbeam"))

    assert [scan.view_id for scan in found] == list(range(8))
    assert sum(len(scan.detections) for scan in found) == 5355


# ------------------------------------------- out through export, back in again


def test_a_project_s_exported_scans_import_back_as_the_same_scans(tmp_path):
    """The 2D zip is how scans leave a project, and --import-from is how they
    come back: every scan, every LED, where it was. Bench step M5."""
    import io
    import zipfile

    from utils import SCANS, get_all_2d_led_maps, get_test_dir

    from marimapper.ui import exports
    from marimapper.ui.state import Detection, MMState, Scan

    leds = get_all_2d_led_maps(get_test_dir(SCANS))
    state = MMState()
    state.scans = [
        Scan(
            view_id=view_id,
            detections=[
                Detection(led.led_id, led.u, led.v)
                for led in leds
                if led.view_id == view_id
            ],
        )
        for view_id in sorted({led.view_id for led in leds})
    ]

    with zipfile.ZipFile(io.BytesIO(exports.scans_2d(state).content)) as archive:
        archive.extractall(tmp_path)
    back = imports.scans_from(tmp_path)

    def as_found(scan):
        return sorted((d.led_id, round(d.u, 6), round(d.v, 6)) for d in scan.detections)

    # import numbers scans in file name order, so compare them as a set
    assert sorted(map(as_found, back)) == sorted(map(as_found, state.scans))
