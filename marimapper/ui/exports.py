"""Exports: a project as files for something else, returned as bytes."""

import io
import re
import zipfile
from dataclasses import dataclass

from marimapper import mvr
from marimapper.backends import backend_utils
from marimapper.file_tools import leds_2d_csv, leds_3d_csv
from marimapper.led import LedMap
from marimapper.ui import patching, scans
from marimapper.ui.state import MMState, Scan

# the buttons, saying what comes out
SCANS_2D = "Download 2D Scans"
MAP_3D_KIND = "Download 3D Map"
MVR_KIND = "Download MVR"
# and one per driver offering its own map file: backend_utils.downloads()

# when it was taken and what it swept: led_map_2d_26-Nov-10-49-56_0-127.csv
MAP_2D = "led_map_2d_{taken}{swept}.csv"
MAP_3D = "led_map_3d.csv"
MVR_FILE = "led_map.mvr"
# a browser takes one file at a time
SCANS_ARCHIVE = "led_maps_2d.zip"


class NothingToExport(RuntimeError):
    """Asked for a file there is no data to put in."""


class NoSuchExport(ValueError):
    """Asked for a kind nobody offers."""


@dataclass
class Download:
    filename: str
    content: bytes
    note: str = ""  # something to say about it, once it is sent


def scan_filename(scan: Scan) -> str:
    """led_map_2d_26-Nov-10-49-56_0-127.csv, from the scan's name and range."""
    # "26 Nov 10:49:56": spaces and colons are no good in a filename
    taken = re.sub(r"[^0-9A-Za-z]+", "-", scan.label).strip("-")
    swept = re.sub(r"\s+", "", scan.scan_range)
    return MAP_2D.format(
        taken=taken or scan.view_id, swept=f"_{swept}" if swept else ""
    )


def scans_2d(state: MMState) -> Download:
    """Every enabled scan as its own CSV, zipped."""
    active = state.active_scans()
    if not active:
        raise NothingToExport("No scans to export. Run one first.")

    buffer = io.BytesIO()
    written = set()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for scan in active:
            filename = scan_filename(scan)
            if filename in written:  # two named alike: the view id tells them apart
                filename = filename.replace(".csv", f"_{scan.view_id}.csv")
            written.add(filename)
            archive.writestr(filename, leds_2d_csv(scans.detections_for(scan)))

    return Download(SCANS_ARCHIVE, buffer.getvalue())


def a_map(leds_3d: LedMap) -> LedMap:
    if not len(leds_3d):
        raise NothingToExport("Nothing has been reconstructed yet.")
    return leds_3d


def map_3d(leds_3d: LedMap) -> Download:
    return Download(MAP_3D, leds_3d_csv(a_map(leds_3d)).encode())


def map_mvr(leds_3d: LedMap, state: MMState, library) -> Download:
    """A fixture for each LED given one under Fixtures; the rest are left out.

    library: where their GDTF files are. One that isn't there stops it: a file
    with those LEDs quietly missing would be found out at the desk."""
    total = len(a_map(leds_3d))
    if not state.patches:
        raise NothingToExport(
            "Nothing exported: no LEDs have a fixture. Choose a GDTF for some "
            "under Fixtures."
        )
    mapped = {int(led_id) for led_id in leds_3d.ids}
    # an LED out of the map still takes its fixture's channels, so one whose
    # GDTF is missing would move every address after it. Only those after
    # the last LED in the map move nothing
    last = max(mapped)
    wanted = [patch for patch in state.patches if patch.led_ids()[0] <= last]
    lost = patching.missing(wanted, library)
    if lost:
        raise NothingToExport(
            f"Nothing exported. {patching.why_missing(lost, library)}"
        )

    fixtures = patching.resolved(state.patches, library)
    placed = len(mapped.intersection(fixtures))
    if not placed:
        raise NothingToExport(
            "Nothing exported: none of the LEDs with a fixture are in the map."
        )

    note = f"Exported all {total} LEDs."
    if placed < total:
        left_out = total - placed
        have = "has" if left_out == 1 else "have"
        note = f"Exported {placed} of {total} LEDs. {left_out} {have} no fixture."
    return Download(MVR_FILE, mvr.mvr_file(leds_3d, state.name, fixtures), note)


def map_positions(leds_3d: LedMap) -> dict:
    """{led_id: (x, y, z)} for every placed LED: what a driver is handed."""
    return {
        int(led_id): tuple(float(axis) for axis in position)
        for led_id, position in zip(leds_3d.ids, leds_3d.positions, strict=True)
    }


def driver_download(spec, leds_3d: LedMap) -> Download:
    filename, content = spec.driver_class().download_map(map_positions(a_map(leds_3d)))
    return Download(filename, content)


def build(kind: str, state: MMState, leds_3d: LedMap, library=None) -> Download:
    """The file a button names. Raises NothingToExport or NoSuchExport.
    library: the GDTF files there are, which only an MVR wants."""
    if kind == SCANS_2D:
        return scans_2d(state)
    if kind == MAP_3D_KIND:
        return map_3d(leds_3d)
    if kind == MVR_KIND:
        return map_mvr(leds_3d, state, library)

    spec = backend_utils.by_download_label(kind)
    if spec is None:
        raise NoSuchExport(f"No such export: {kind}")
    return driver_download(spec, leds_3d)
