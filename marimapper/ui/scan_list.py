"""The project's scans, one row each, with the strip it was watched through.

Deleting asks first: there is no other copy of a scan. Each row's name ends
with whether its camera made it into the map. Its buttons sit on one compact
line, Disable or Enable and Delete: viser's buttons are always the panel's
full width, and a full-width Delete under every scan was the loudest thing in
the tab.

Rows are kept and changed in place: one is added for a new scan and removed
with its scan, and nothing else rebuilds them. Rebuilding every row on each
change fought whoever was using the list, and could leave viser showing none
of them until the tab was collapsed and opened again.
"""

import statistics
from dataclasses import dataclass, field

import viser

from marimapper import palette
from marimapper.ui import movement, ranges, scans
from marimapper.ui.commands import CommandQueue, from_a_person
from marimapper.ui.custom_ui_elements import get_confirmation, progress_image, stretched
from marimapper.ui.state import MMState, Scan
from marimapper.ui.ui_style import hex_color

# HTML, not markdown: the line is wrapped in a span, which markdown stops at
RECONSTRUCTED = "<em>Reconstructed</em>"
UNRECONSTRUCTIBLE = "<strong>Unreconstructible</strong>"
POOR_OVERLAP = "<strong>Unreconstructible, too little overlap</strong>"
DISABLED = "<em>Disabled</em>"
NOT_YET = "<em>Not reconstructed yet</em>"
NO_SCANS = "_No scans yet_"

DISABLE = "Disable"
ENABLE = "Enable"
DELETE = "Delete"


# a scan's error over the median of the placed scans' that makes it poor, and
# bad. On the highbeam example all eight sat within 0.049-0.053% of the width,
# and a camera knocked 0.5% of the width halfway through a scan doubled its
# error, 1% nearly quadrupled it. On the tractor (298 scans) these flagged 6,
# and leaving those 6 out cut the map's error 4.5%; 6 random scans, under 1%
POOR = 2.0
BAD = 3.0
# fewer placed scans than this have no median worth judging by
JUDGED_FROM = 3


def error_ratings(errors: dict) -> dict:
    """view id -> how its error compares: "", "poor" or "bad".
    errors: view id -> RMS error, as a share of the width, of placed scans."""
    if len(errors) < JUDGED_FROM:
        return {view_id: "" for view_id in errors}
    middle = statistics.median(errors.values())
    ratings = {}
    for view_id, error in errors.items():
        if middle > 0 and error > BAD * middle:
            ratings[view_id] = "bad"
        elif middle > 0 and error > POOR * middle:
            ratings[view_id] = "poor"
        else:
            ratings[view_id] = ""
    return ratings


RATING_COLORS = {
    "poor": palette.YELLOW,
    "bad": palette.RED,
}


def error_text(error: float, rating: str = "") -> str:
    """· error 0.05%, and why it stands out in its colour if it does."""
    said = f"error {movement.percent(error, places=2)}"
    if not rating:
        return f" · {said}"
    colour = hex_color(RATING_COLORS[rating])
    return f' · <span style="color: {colour}"><strong>{said}, {rating}</strong></span>'


def actions_for(scan: Scan) -> tuple:
    """The row's buttons: what pressing each would do."""
    return (DISABLE if scan.enabled else ENABLE, DELETE)


# the whole line in its camera's colour in the 3D view; not yet, the panel's
LINE_COLORS = {
    RECONSTRUCTED: palette.CAMERA_PLACED,
    UNRECONSTRUCTIBLE: palette.CAMERA_UNPLACEABLE,
    POOR_OVERLAP: palette.CAMERA_POOR_OVERLAP,
    DISABLED: palette.CAMERA_DISABLED,
}


def status(
    scan: Scan, reconstructed=frozenset(), left_out=frozenset(), overlap=None
) -> str:
    """Whether the scan's camera is in the map, as its row says it. overlap:
    how many of its LEDs another scan saw too; unknown, it is taken as enough."""
    if not scan.enabled:
        return DISABLED
    if scan.view_id in left_out:
        if overlap is not None and overlap < palette.GOOD_OVERLAP:
            return POOR_OVERLAP
        return UNRECONSTRUCTIBLE
    if scan.view_id in reconstructed:
        return RECONSTRUCTED
    return NOT_YET  # no map yet, or one still to come with it in


def describe(scan: Scan) -> str:
    """The row's name: what it is called, how much it found, what it swept."""
    name = scans.name_of(scan)
    found = len(scan.detections)
    swept = scan.scan_range

    said = [f"{found} LEDs"] if found else []
    if swept:
        said.append(swept)

    return f"{name} ({', '.join(said)})" if said else name


def title(
    scan: Scan,
    reconstructed=frozenset(),
    left_out=frozenset(),
    overlap=None,
    error=None,
    rating="",
) -> str:
    """The row's name, then under it whether it is in the map and, placed,
    how far off its LEDs land: all in the colour of its camera."""
    said = status(scan, reconstructed, left_out, overlap)
    line = f"<strong>{describe(scan)}</strong><br>{said}"
    if said == RECONSTRUCTED and error is not None:
        line += error_text(error, rating)
    colour = LINE_COLORS.get(said)
    if colour is None:
        return line
    return f'<span style="color: {hex_color(colour)}">{line}</span>'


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
    strip: object
    actions: object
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

    def render(
        self,
        state: MMState,
        reconstructed=frozenset(),
        left_out=frozenset(),
        errors=None,
    ):
        """reconstructed and left_out: view ids whose camera the map placed,
        and couldn't place. errors: view id -> each placed scan's RMS error."""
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
        overlaps = scans.overlaps(state.active_scans())
        # judged against the scans in the map now: enabled and placed
        active = {scan.view_id for scan in state.active_scans()}
        errors = {
            view_id: error
            for view_id, error in (errors or {}).items()
            if view_id in active and view_id in reconstructed
        }
        ratings = error_ratings(errors)
        for scan in state.scans:
            row = self._rows.get(scan.view_id)
            if row is None:
                self._rows[scan.view_id] = self.add_row(scan, span)
                row = self._rows[scan.view_id]
            overlap = overlaps.get(scan.view_id)
            self.update_row(
                row,
                scan,
                span,
                reconstructed,
                left_out,
                overlap,
                errors.get(scan.view_id),
                ratings.get(scan.view_id, ""),
            )

    def update_row(
        self,
        row: Row,
        scan: Scan,
        span,
        reconstructed,
        left_out,
        overlap=None,
        error=None,
        rating="",
    ):
        row.name = scans.name_of(scan)
        said = title(scan, reconstructed, left_out, overlap, error, rating)
        if row.title.content != said:
            row.title.content = said
        actions = actions_for(scan)
        if tuple(row.actions.options) != actions:
            row.actions.options = actions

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
                strip=self._gui.add_image(strip_for(scan, span)),
                actions=self._gui.add_button_group("Scan", actions_for(scan)),
                strip_from=drawn_from(scan, span),
            )
        row.handles = [row.title, row.strip, row.actions]

        @row.actions.on_click
        @from_a_person
        def _(event):
            pressed = event.target.value
            if pressed == DELETE:
                get_confirmation(
                    client=event.client,
                    message=f"Delete {row.name}?",
                    yes_lambda=lambda: self._commands.later(
                        self._app.scanning.delete, view_id
                    ),
                )
                return
            # as the button said when pressed: pressed twice, it doesn't flip back
            self._commands.later(
                self._app.scanning.update, view_id, enabled=pressed == ENABLE
            )

        return row
