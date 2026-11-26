"""The project's scans, one row each, with the strip it was watched through.

Deleting asks first: there is no other copy of a scan. Each row's name ends
with whether its camera made it into the map.

Rows are kept and changed in place: one is added for a new scan and removed
with its scan, and nothing else rebuilds them. Rebuilding every row on each
change fought whoever was using the list, and could leave viser showing none
of them until the tab was collapsed and opened again.
"""

from dataclasses import dataclass, field

import viser

from marimapper.scene import DISABLED_COLOR, PLACED_COLOR, UNPLACEABLE_COLOR
from marimapper.ui import ranges, scans
from marimapper.ui.commands import CommandQueue, from_a_person
from marimapper.ui.custom_ui_elements import get_confirmation, progress_image, stretched
from marimapper.ui.sidebar import set_value
from marimapper.ui.state import MMState, Scan
from marimapper.ui.ui_style import colored, hex_color

# each in its camera's colour in the 3D view
RECONSTRUCTED = colored("Reconstructed", hex_color(PLACED_COLOR), "em")
UNRECONSTRUCTIBLE = colored("Unreconstructible", hex_color(UNPLACEABLE_COLOR))
DISABLED = colored("Disabled", hex_color(DISABLED_COLOR), "em")
NOT_YET = "_Not reconstructed yet_"
NO_SCANS = "_No scans yet_"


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


def title(scan: Scan, reconstructed=frozenset(), left_out=frozenset()) -> str:
    """The row's first line: its name, then whether it is in the map."""
    return f"**{describe(scan)}** · {status(scan, reconstructed, left_out)}"


def strip_for(scan: Scan, span=None):
    """The scan's strip as it finished, drawn across span so rows compare."""
    asked = ranges.selection(scan.scan_range)
    seen = {detection.led_id for detection in scan.detections}

    if not asked:
        # imported, or from before the range was recorded
        asked = sorted(seen)

    return stretched(progress_image(asked, {led: led in seen for led in asked}, span))


def drawn_from(scan: Scan, span) -> tuple:
    """What a row's strip is drawn from: when it changes, the strip is redrawn."""
    return span, scan.scan_range, scans.bounds_of(scan), len(scan.detections)


@dataclass
class Row:
    """One scan's widgets, and what they last showed."""

    name: str
    title: object
    enabled: object
    strip: object
    delete: object
    strip_from: tuple
    handles: list = field(default_factory=list)


class ScanList:

    def __init__(self, gui: viser.GuiApi, container, commands: CommandQueue, app):
        self._gui = gui
        self._container = container
        self._commands = commands
        self._app = app
        self._rows: dict = {}  # view id -> Row, in the order they are shown
        self._none = None

    @property
    def _handles(self) -> list:
        """Everything the list has put up: its 'no scans' line, then each row."""
        rows = [handle for row in self._rows.values() for handle in row.handles]
        return ([self._none] if self._none is not None else []) + rows

    def render(self, state: MMState, reconstructed=frozenset(), left_out=frozenset()):
        """reconstructed and left_out: view ids whose camera the map placed,
        and couldn't place."""
        if self._none is None:
            with self._container:
                self._none = self._gui.add_markdown(NO_SCANS)
        if self._none.visible != (not state.scans):
            self._none.visible = not state.scans

        wanted = [scan.view_id for scan in state.scans]
        for view_id in [view_id for view_id in self._rows if view_id not in wanted]:
            self.remove_row(view_id)

        # rows only ever join at the end; any other order is drawn again
        kept = [view_id for view_id in wanted if view_id in self._rows]
        if kept != list(self._rows) or wanted[: len(kept)] != kept:
            for view_id in list(self._rows):
                self.remove_row(view_id)

        span = scans.span(state)
        for scan in state.scans:
            row = self._rows.get(scan.view_id)
            if row is None:
                self._rows[scan.view_id] = self.add_row(scan, span)
                row = self._rows[scan.view_id]
            self.update_row(row, scan, span, reconstructed, left_out)

    def update_row(self, row: Row, scan: Scan, span, reconstructed, left_out):
        row.name = scans.name_of(scan)
        said = title(scan, reconstructed, left_out)
        if row.title.content != said:
            row.title.content = said
        set_value(row.enabled, scan.enabled)

        strip_from = drawn_from(scan, span)
        if row.strip_from != strip_from:
            row.strip.image = strip_for(scan, span)
            row.strip_from = strip_from

    def remove_row(self, view_id: int) -> None:
        for handle in reversed(self._rows.pop(view_id).handles):
            handle.remove()

    def add_row(self, scan: Scan, span=None) -> Row:
        view_id = scan.view_id

        with self._container:
            row = Row(
                name=scans.name_of(scan),
                title=self._gui.add_markdown(title(scan)),
                enabled=self._gui.add_checkbox("Enable", scan.enabled),
                strip=self._gui.add_image(strip_for(scan, span)),
                delete=self._gui.add_button("Delete", icon=viser.Icon.TRASH),
                strip_from=drawn_from(scan, span),
            )
        row.handles = [row.title, row.enabled, row.strip, row.delete]

        @row.enabled.on_update
        @from_a_person
        def _(event):
            self._commands.later(
                self._app.scanning.update, view_id, enabled=event.target.value
            )

        @row.delete.on_click
        @from_a_person
        def _(event):
            get_confirmation(
                client=event.client,
                message=f"Delete {row.name}?",
                yes_lambda=lambda: self._commands.later(
                    self._app.scanning.delete, view_id
                ),
            )

        return row
