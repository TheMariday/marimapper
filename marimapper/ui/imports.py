"""Reading 2D map CSVs into a project, numbered from zero in file order."""

from pathlib import Path

from marimapper.file_tools import load_detections
from marimapper.ui import scans
from marimapper.ui.state import Detection, Scan


class NothingToImport(RuntimeError):
    """Asked to read maps from somewhere that hasn't got any."""


def span(detections: list) -> str:
    """Everything between the first and last LED seen: all an import can claim."""
    if not detections:
        return ""

    found = [detection.led_id for detection in detections]
    return f"{min(found)}-{max(found)}"


def scan_from(path: Path, view_id: int) -> Scan:
    try:
        leds = load_detections(path, view_id)
    except (OSError, UnicodeDecodeError):  # unreadable, or not text: not a map
        return None
    if not leds:
        return None

    detections = [
        Detection(led.led_id, float(led.point.u()), float(led.point.v()))
        for led in leds
    ]
    return Scan(
        view_id=view_id,
        # named for when it was taken: the file's time is as near as we get
        label=scans.named_at(path.stat().st_mtime),
        scan_range=span(detections),
        detections=detections,
    )


def scans_from(directory) -> list:
    """Every 2D map in a directory, as scans numbered from zero without gaps."""
    directory = Path(directory)
    if not directory.is_dir():
        raise NothingToImport(f"{directory} is not a directory")

    found = []
    for path in sorted(directory.glob("*.csv")):
        scan = scan_from(path, len(found))
        if scan is not None:
            found.append(scan)

    if not found:
        raise NothingToImport(f"No 2D maps in {directory}")

    return found
