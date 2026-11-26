"""Exports: a project as files for something else, returned as bytes."""

import io
import re
import zipfile
from dataclasses import dataclass

from marimapper.backends import backend_utils
from marimapper.file_tools import leds_2d_csv, leds_3d_csv, leds_3d_ply
from marimapper.ui import scans
from marimapper.ui.state import MMState, Scan

# the buttons, saying what comes out
SCANS_2D = "2D Scans (csv)"
MAP_3D_KIND = "3D Map (csv)"
MAP_3D_KIND_PLY = "3D Map (ply)"
# and one per driver offering its own map file: backend_utils.downloads()

# when it was taken and what it swept: led_map_2d_26-Nov-10-49-56_0-127.csv
MAP_2D = "led_map_2d_{taken}{swept}.csv"
MAP_3D = "led_map_3d.csv"
MAP_3D_PLY = "led_map_3d.ply"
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


def scan_filename(scan: Scan) -> str:
    """led_map_2d_26-Nov-10-49-56_0-127.csv, from the scan's name and range."""
    # "26 Nov 10:49:56": spaces and colons are no good in a filename
    taken = re.sub(r"[^0-9A-Za-z]+", "-", scan.label).strip("-")
    swept = re.sub(r"\s+", "", scans.range_of(scan))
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


def a_map(leds_3d: list) -> list:
    if not leds_3d:
        raise NothingToExport("Nothing has been reconstructed yet.")
    return leds_3d


def map_3d(leds_3d: list) -> Download:
    return Download(MAP_3D, leds_3d_csv(a_map(leds_3d)).encode())


def map_3d_ply(leds_3d: list) -> Download:
    return Download(MAP_3D_PLY, leds_3d_ply(a_map(leds_3d)).encode())


def map_positions(leds_3d: list) -> dict:
    """{led_id: (x, y, z)} for every placed LED: what a driver is handed."""
    return {
        led.led_id: tuple(float(axis) for axis in led.point.position)
        for led in leds_3d
        if led.has_position()
    }


def driver_download(spec, leds_3d: list, led_count: int) -> Download:
    filename, content = spec.driver_class().download_map(
        map_positions(a_map(leds_3d)), led_count
    )
    return Download(filename, content)


def strip_length(state: MMState, backend_leds: int) -> int:
    """How many LEDs a driver's map file needs room for: a floor, not the answer."""
    return max(backend_leds, scans.led_count(state))


def build(kind: str, state: MMState, leds_3d: list, backend_leds: int) -> Download:
    """The file a button names. Raises NothingToExport or NoSuchExport."""
    if kind == SCANS_2D:
        return scans_2d(state)
    if kind == MAP_3D_KIND:
        return map_3d(leds_3d)
    if kind == MAP_3D_KIND_PLY:
        return map_3d_ply(leds_3d)

    spec = backend_utils.by_download_label(kind)
    if spec is None:
        raise NoSuchExport(f"No such export: {kind}")
    return driver_download(spec, leds_3d, strip_length(state, backend_leds))
