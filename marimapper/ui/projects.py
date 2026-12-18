"""The open project: opening, starting, switching, and when to save.

Opening and starting both end in switched(). A saved field changing is
written within SAVE_SOON_SECONDS; switching and quitting save at once.
"""

import logging
import re
import time
from pathlib import Path

from marimapper.ui.commands import needs_the_camera
from marimapper.file_tools import load_detections
from marimapper.ui import project, scans
from marimapper.events import PipelineError
from marimapper.ui.state import Detection, MMState, Scan

# a cap, not a restarting delay: a dragged slider is dozens of changes a second
SAVE_SOON_SECONDS = 2.0


# somebody else's 2D map CSVs, read in as scans numbered from zero in file order


class NothingToImport(RuntimeError):
    """Asked to read maps from somewhere that hasn't got any."""


def span(detections: list) -> str:
    """Everything between the first and last LED seen: all an import can claim."""
    if not detections:
        return ""

    found = [detection.led_id for detection in detections]
    return f"{min(found)}-{max(found)}"


def scan_from(path: Path, view_id: int, taken_at: float | None = None) -> Scan:
    """taken_at: when to name it for; the file's time if not given."""
    try:
        leds = load_detections(path, view_id)
    except (OSError, UnicodeDecodeError):  # unreadable, or not text: not a map
        return None
    if not leds:
        return None

    detections = [Detection(led.led_id, led.u, led.v) for led in leds]
    return Scan(
        view_id=view_id,
        # named for when it was taken: the file's time is as near as we get
        label=scans.named_at(path.stat().st_mtime if taken_at is None else taken_at),
        scan_range=span(detections),
        detections=detections,
    )


def in_number_order(path: Path) -> list:
    """Sorts led_map_2d_2.csv before led_map_2d_10.csv, as V3 numbered them."""
    return [
        (0, int(part), "") if part.isdigit() else (1, 0, part.lower())
        for part in re.split(r"(\d+)", path.name)
    ]


def scans_from(directory) -> list:
    """Every 2D map in a directory, as scans numbered from zero without gaps."""
    directory = Path(directory)
    if not directory.is_dir():
        raise NothingToImport(f"{directory} is not a directory")

    found = []
    last = None  # when the last one found is named for
    for path in sorted(directory.glob("*.csv"), key=in_number_order):
        # files copied together share a time: a second after the last keeps
        # every name its own
        taken_at = path.stat().st_mtime
        if last is not None:
            taken_at = max(taken_at, last + 1)
        scan = scan_from(path, len(found), taken_at)
        if scan is not None:
            found.append(scan)
            last = taken_at

    if not found:
        raise NothingToImport(f"No 2D maps in {directory}")

    return found


class Projects:
    def __init__(self, app):
        self._app = app
        self._state = app.state
        self._save_due_at = None  # when a save_soon() falls due
        self._save_failing = False  # said once, not every retry

    def refuse_while_scanning(self) -> None:
        if self._state.mid_scan():
            raise PipelineError(
                "Finish the scan, and save or discard it, before changing project"
            )

    @needs_the_camera
    def load(self, name: str) -> None:
        """Open a saved project, once the backend is down."""
        self.refuse_while_scanning()
        logging.info("Marimapper UI loading project %s", name)
        self.save_before_leaving()
        self._app.led_backend.disconnect(then=lambda: self.opened(name))

    def open_example(self, example: str) -> None:
        """Copy a shipped example into the projects folder, and open the copy."""
        self.refuse_while_scanning()
        name = project.copy_example(example)
        self._app.say(f"Copied the {example} example as {name}")
        self.load(name)

    @needs_the_camera
    def new(self, name: str) -> None:
        """Start an empty project, once the backend is down."""
        self.refuse_while_scanning()
        self.save_before_leaving()
        self._app.led_backend.disconnect(then=lambda: self.started(name))

    def opened(self, name: str) -> None:
        try:
            self._state.load_json(project.load(name))
        except (OSError, ValueError, TypeError, KeyError) as broken:
            # load_json is all or nothing, so the open project is intact
            raise PipelineError(f"Could not open {name}: {broken}") from broken

        self.switched(name)
        # the map is never saved, so build one whatever auto-reconstruct says
        self._app.mapping.reconstruct_now()
        logging.info("Marimapper UI loaded project from %s", project.path_for(name))

    def started(self, name: str) -> None:
        self._state.load_json(MMState().to_json())
        self.switched(name)
        self.save()

    def switched(self, name: str) -> None:
        """Clear what the last project left behind, whichever way this one arrived."""
        app, state = self._app, self._state
        # the filename names the project, not the copy inside it
        state.name = name
        state.projects_opened += 1  # back to the Capture tab
        state.selected_leds = ""  # another project's LEDs

        # the last project's scans share view ids with this one's
        app.scanning.abandon()
        app.mapping.forget_project()

        # both panels show what this project saved
        app.led_backend.choose(state.backend)
        app.camera_panel.fill(state)
        app.cameras.take_saved()
        app.cameras.refresh()

        # what was just read in is not a change
        state.take_project_changed()

    @needs_the_camera
    def import_from(self, name: str, directory=None) -> None:
        """Start a project under this name from a directory of 2D maps."""
        self.refuse_while_scanning()
        directory = Path(directory or self._app.import_from or "")

        try:
            found = scans_from(directory)
        except NothingToImport as empty:
            raise PipelineError(str(empty)) from empty

        self.save_before_leaving()
        self.started(name)
        self._state.scans = found
        self._app.mapping.request_reconstruction()
        self._app.say(f"Imported {len(found)} scans from {directory}")

    def rename(self, old: str, new: str) -> None:
        """Rename a project; the open one is saved first."""
        if old == self._state.name:
            self.save_before_leaving()

        project.rename(old, new)

        if old == self._state.name:
            self._state.name = new

        self._app.say(f"Renamed {old} to {new}")

    def delete(self, name: str) -> None:
        project.delete(name)
        self._app.say(f"Deleted project {name}")

    def save_before_leaving(self) -> None:
        """Save, or refuse to go: what isn't on disk would be lost."""
        if not self.save():
            raise PipelineError(
                f"{self._state.name} could not be saved, so it stays open"
            )

    def save_soon(self) -> None:
        """Save within SAVE_SOON_SECONDS, however many more changes come first."""
        if self._save_due_at is None:
            self._save_due_at = time.time() + SAVE_SOON_SECONDS

    def save(self) -> bool:
        """Write it now. A failure is said, once, and tried again soon: what is
        not on disk yet is still in memory, and a full disk or a pulled drive
        used to end the process and take it all with it."""
        self._save_due_at = None
        if not self._state.name:
            return True

        try:
            project.save(self._state.name, self._state.to_json())
        except OSError as failure:
            logging.exception("could not save the project")
            if not self._save_failing:
                self._app.say(
                    f"Could not save {self._state.name}: {failure}. "
                    "Trying again; nothing is lost while Marimapper stays open.",
                    error=True,
                )
            self._save_failing = True
            self.save_soon()
            return False

        if self._save_failing:
            self._app.say(f"Saved {self._state.name} again.")
        self._save_failing = False
        logging.info(
            "Marimapper UI saved project to %s", project.path_for(self._state.name)
        )
        return True

    def tick(self) -> None:
        if self._state.take_project_changed():
            self.save_soon()
        if self._save_due_at is not None and time.time() >= self._save_due_at:
            self.save()
