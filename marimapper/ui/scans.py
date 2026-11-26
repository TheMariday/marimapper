"""The scans of a project and the detections in them: plain functions."""

import time
from collections import Counter
from dataclasses import replace

from marimapper.led import LED2D, Point2D
from marimapper.ui import ranges
from marimapper.ui.state import MMState, Scan

SCAN_NAMED_AFTER = "%d %b %H:%M:%S"


def next_view_id(state: MMState) -> int:
    return max((scan.view_id for scan in state.scans), default=-1) + 1


def by_view_id(state: MMState, view_id: int):
    return next((scan for scan in state.scans if scan.view_id == view_id), None)


def named_at(when: float = None) -> str:
    return time.strftime(
        SCAN_NAMED_AFTER, time.localtime(time.time() if when is None else when)
    )


def name_of(scan: Scan) -> str:
    """What to call a scan: when it was started."""
    return scan.label or f"Scan {scan.view_id}"


def name_for(state: MMState, view_id: int, started: str = "") -> str:
    """The same, for a view that may still be being captured."""
    scan = by_view_id(state, view_id)
    return name_of(scan if scan is not None else Scan(view_id, label=started))


def unplaced(state: MMState, placed: set, capturing=None) -> list:
    """The view ids with detections but no camera pose, sorted."""
    view_ids = {scan.view_id for scan in state.active_scans()}
    if capturing is not None:
        view_ids.add(capturing)
    return sorted(view_ids - placed)


def detections_for(scan: Scan) -> list:
    return [LED2D(d.led_id, scan.view_id, Point2D(d.u, d.v)) for d in scan.detections]


def points_for(scan: Scan) -> list:
    return [(d.u, d.v) for d in scan.detections]


def leds_2d(state: MMState) -> list:
    """The detections from every enabled scan."""
    leds = []
    for scan in state.active_scans():
        leds.extend(detections_for(scan))
    return leds


def overlaps(active: list) -> dict:
    """view id -> how many of its LEDs another of these scans saw too."""
    cameras = Counter()
    for scan in active:
        cameras.update({d.led_id for d in scan.detections})
    return {
        scan.view_id: sum(
            1 for led_id in {d.led_id for d in scan.detections} if cameras[led_id] >= 2
        )
        for scan in active
    }


def with_change(scans: list, view_id: int, **changes) -> list:
    return [
        replace(scan, **changes) if scan.view_id == view_id else scan for scan in scans
    ]


def without(scans: list, view_id: int) -> list:
    return [scan for scan in scans if scan.view_id != view_id]


def bounds_of(scan: Scan):
    """The lowest and highest LED this scan's row covers, or None."""
    asked = ranges.bounds(scan.scan_range)
    if asked:
        return asked

    seen = [detection.led_id for detection in scan.detections]
    return (min(seen), max(seen)) if seen else None


def span(state: MMState) -> tuple:
    """The lowest and highest LED any row covers, so rows share one scale."""
    found = [bounds for bounds in map(bounds_of, state.scans) if bounds]

    if not found:
        return (0, 0)

    return (min(low for low, _ in found), max(high for _, high in found))


def range_of(scan: Scan) -> str:
    """What this scan swept, as text, holes and all."""
    if scan.scan_range:
        return scan.scan_range

    bounds = bounds_of(scan)
    return f"{bounds[0]}-{bounds[1]}" if bounds else ""


def led_count(state: MMState) -> int:
    """One past the highest LED any scan saw: a floor for the strip's length."""
    return max(
        (
            detection.led_id + 1
            for scan in state.active_scans()
            for detection in scan.detections
        ),
        default=0,
    )
