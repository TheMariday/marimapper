"""The project's scans, one row each, with the strip it was watched through.

Deleting asks first: there is no other copy of a scan. Each row says whether
its camera made it into the map, on a line that is always there and is
changed in place, so nothing below it moves.
"""

import viser

from marimapper.ui import ranges, scans
from marimapper.ui.commands import CommandQueue, from_a_person
from marimapper.ui.custom_ui_elements import get_confirmation, progress_image, stretched
from marimapper.ui.state import MMState, Scan

RECONSTRUCTED = "_Reconstructed_"
UNRECONSTRUCTIBLE = "**Unreconstructible**"
NOT_YET = "_Not reconstructed yet_"
DISABLED = "_Disabled_"


def status(scan: Scan, reconstructed=frozenset(), left_out=frozenset()) -> str:
    """Whether the scan's camera is in the map, as its row says it."""
    if not scan.enabled:
        return DISABLED
    if scan.view_id in left_out:
        return UNRECONSTRUCTIBLE
    if scan.view_id in reconstructed:
        return RECONSTRUCTED
    return NOT_YET  # no map yet, or one still to come with it in


def describe(scan: Scan) -> str:
    """The row's name: what it is called, how much it found, what it swept."""
    name = scans.name_of(scan)
    found = len(scan.detections)
    swept = scans.range_of(scan)

    said = [f"{found} LEDs"] if found else []
    if swept:
        said.append(swept)

    return f"{name} ({', '.join(said)})" if said else name


def strip_for(scan: Scan, span=None):
    """The scan's strip as it finished, drawn across span so rows compare."""
    asked = ranges.selection(scan.scan_range)
    seen = {detection.led_id for detection in scan.detections}

    if not asked:
        # imported, or from before the range was recorded
        asked = sorted(seen)

    return stretched(progress_image(asked, {led: led in seen for led in asked}, span))


class ScanList:
    """Rebuilds only when the scans change: rebuilding fights whoever is using it."""

    def __init__(self, gui: viser.GuiApi, container, commands: CommandQueue, app):
        self._gui = gui
        self._container = container
        self._commands = commands
        self._app = app
        self._handles: list = []
        self._statuses: dict = {}  # view id -> its row's status line
        self._signature = None

    @staticmethod
    def signature(state: MMState):
        # every strip is drawn across the span, so it is part of what changed
        return scans.span(state), tuple(
            (
                scan.view_id,
                scan.enabled,
                scan.label,
                scan.scan_range,
                len(scan.detections),
            )
            for scan in state.scans
        )

    def render(self, state: MMState, reconstructed=frozenset(), left_out=frozenset()):
        """reconstructed and left_out: view ids whose camera the map placed,
        and couldn't place. Those only change a row's status line."""
        signature = self.signature(state)
        if signature != self._signature:
            self._signature = signature
            self.rebuild(state)

        for scan in state.scans:
            line = self._statuses.get(scan.view_id)
            said = status(scan, reconstructed, left_out)
            if line is not None and line.content != said:
                line.content = said

    def rebuild(self, state: MMState):
        # children before the folder they live in
        for handle in reversed(self._handles):
            handle.remove()
        self._handles = []
        self._statuses = {}

        span = scans.span(state)

        with self._container:
            if not state.scans:
                self._add(self._gui.add_markdown("_No scans yet_"))

            for scan in state.scans:
                self.add_row(scan, span)

    def _add(self, handle):
        self._handles.append(handle)
        return handle

    def add_row(self, scan: Scan, span=None):
        self._add(self._gui.add_markdown(f"**{describe(scan)}**"))
        # render() says what it is; always there, so the rows never shift
        self._statuses[scan.view_id] = self._add(self._gui.add_markdown(status(scan)))

        # bound as a default, or every row's callback sees the last scan
        enabled = self._add(self._gui.add_checkbox("Enable", scan.enabled))

        @enabled.on_update
        @from_a_person
        def _(event, view_id=scan.view_id):
            self._commands.later(
                self._app.scanning.update, view_id, enabled=event.target.value
            )

        self._add(self._gui.add_image(strip_for(scan, span)))

        delete = self._add(self._gui.add_button("Delete", icon=viser.Icon.TRASH))
        name = scans.name_of(scan)

        @delete.on_click
        @from_a_person
        def _(event, view_id=scan.view_id, name=name):
            get_confirmation(
                client=event.client,
                message=f"Delete {name}?",
                yes_lambda=lambda: self._commands.later(
                    self._app.scanning.delete, view_id
                ),
            )
