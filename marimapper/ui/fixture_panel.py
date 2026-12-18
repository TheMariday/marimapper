"""The Fixtures tab: pick LEDs out, and choose the GDTF they are.

What is selected is the app's (see selection); which GDTF and mode the
dropdowns show is only this panel's, until Apply. The rows under Assigned are
kept and changed in place, as the Scans tab's are, and for the same reason.
"""

from dataclasses import dataclass, field

import viser

from marimapper.ui import patching, ranges
from marimapper.ui.commands import CommandQueue, from_a_person
from marimapper.ui.custom_ui_elements import (
    STRIP_WIDTH,
    bind,
    literal,
    marked,
    progress_image,
    set_value,
    stretched,
)
from marimapper.ui.fixture_library import fixtures_directory, title
from marimapper.ui.state import MMState
from marimapper.ui.ui_style import Color

NO_FIXTURE = "None"
NO_LEDS = "_No LEDs selected_"
HOW_TO_SELECT = (
    "Shift+click an LED in the 3D view to add it or take it out, or hold Shift "
    "and drag a box to add everything in it. Or type which: 0-49,100."
)

SELECT = "Select"
REMOVE = "Remove"
# the LEDs in the map with no fixture are a row too, but have none to remove
UNASSIGNED = None

# a patch of scattered LEDs lists more ranges than anybody reads
LONGEST_RANGE = 60


def leds(count: int) -> str:
    return f"{count} LED" if count == 1 else f"{count} LEDs"


def selection_line(text: str, mapped) -> str:
    """What is under the range box: how many LEDs, or what is wrong with it."""
    if not text.strip():
        return NO_LEDS
    chosen = ranges.parse_cached(text)
    if not chosen:
        return ranges.describe(text)
    absent = sum(led not in mapped for led in chosen) if mapped else 0
    said = f"{leds(len(chosen))} selected"
    return f"_{said}, {absent} not in the map_" if absent else f"_{said}_"


def apply_label(count: int, removing: bool) -> str:
    if not count:
        return "Select LEDs to apply"
    if removing:
        return f"Remove fixture from {leds(count)}"
    return f"Apply to {leds(count)}"


def shortened(text: str) -> str:
    """Cut at a comma, with how many ranges were left off."""
    if len(text) <= LONGEST_RANGE:
        return text
    kept = text[:LONGEST_RANGE].rpartition(ranges.SEPARATOR)[0]
    left = text.count(ranges.SEPARATOR) - kept.count(ranges.SEPARATOR)
    return f"{kept} and {left} more"


def row_title(fixture, led_ids, library) -> str:
    """The fixture, then its LEDs, then what is wrong with it if anything is."""
    if fixture is UNASSIGNED:
        name = "No fixture"
    else:
        filename, mode = fixture
        name = literal(title(filename))
        # one mode needs no saying, unless it isn't the one there
        if len(library.modes.get(filename, ())) != 1 or not library.find(*fixture):
            name += f", {literal(mode)}"
    line = f"<strong>{name}</strong><br>{leds(len(led_ids))}: " + shortened(
        ranges.to_text(led_ids)
    )
    if fixture is UNASSIGNED:
        return f"{line}<br><em>Not exported</em>"
    if library.find(*fixture) is None:
        why = patching.why_missing([patching.Patch(*fixture, "")], library)
        return f"{line}<br><strong>{literal(why)}</strong>"
    return line


def row_strip(led_ids, assigned: bool, span):
    """Where its LEDs are along the whole strip: green, or grey with no fixture."""
    first, last = span
    if last - first >= STRIP_WIDTH:
        return marked(led_ids, span, Color.FOUND if assigned else Color.PENDING)
    found = dict.fromkeys(led_ids, True) if assigned else {}
    return stretched(progress_image(led_ids, found, span))


@dataclass
class Row:
    title: object
    strip: object
    actions: object
    strip_from: tuple
    led_ids: tuple
    handles: list = field(default_factory=list)


class FixturePanel:
    def __init__(
        self, gui: viser.GuiApi, container, commands: CommandQueue, state, app
    ):
        self._gui = gui
        self._commands = commands
        self._app = app
        self._library = app.fixtures.library
        self._rows: dict = {}  # (gdtf, mode), or UNASSIGNED -> Row, as shown
        self._titles: dict = {}  # what the dropdown offers -> file name

        with container:
            with gui.add_folder("Selection"):
                self.leds_text = gui.add_text("LEDs", "", hint=HOW_TO_SELECT)
                self.summary = gui.add_markdown(NO_LEDS)
                self.clear_button = gui.add_button(
                    "Clear selection", icon=viser.Icon.X, hint="Selects no LEDs."
                )
                self.gdtf_dropdown = gui.add_dropdown(
                    "GDTF",
                    (NO_FIXTURE,),
                    hint="The fixture these LEDs are. GDTF files put in "
                    f"{fixtures_directory()} appear here.",
                )
                self.mode_dropdown = gui.add_dropdown(
                    "Mode",
                    ("",),
                    visible=False,
                    hint="Which of the GDTF's DMX modes. It sets how many "
                    "channels each LED takes.",
                )
                self.apply_button = gui.add_button(
                    apply_label(0, False), icon=viser.Icon.CHECK
                )
                self.refused = gui.add_markdown("", visible=False)

            self._assigned = gui.add_folder("Assigned")
            with self._assigned:
                self.nothing = gui.add_markdown("_No map yet_")

        self.offer_gdtfs()
        # the bundled pixel rather than None: there to be applied
        if len(self.gdtf_dropdown.options) > 1:
            self.gdtf_dropdown.value = self.gdtf_dropdown.options[1]
        self.offer_modes()

        bind(self.leds_text, state, "selected_leds")
        self.clear_button.on_click(lambda _: commands.later(app.selection.clear))
        self.gdtf_dropdown.on_update(self.chose)
        self.mode_dropdown.on_update(self.chose)
        self.apply_button.on_click(self.apply)

    # these two run on viser's threads

    @from_a_person
    def chose(self, event):
        self._commands.later(self._app.redraw)

    def apply(self, event):
        """What the dropdowns show at the click is what is applied."""
        filename = self._titles.get(self.gdtf_dropdown.value)
        if filename is None:
            self._commands.later(self._app.fixtures.remove_selected)
            return
        modes = list(self._library.modes.get(filename, ()))
        mode = self.mode_dropdown.value
        if modes:  # the dropdown may not have caught up with a new GDTF yet
            self._commands.later(
                self._app.fixtures.assign, filename, mode if mode in modes else modes[0]
            )

    # and the rest on the loop

    def offer_gdtfs(self) -> None:
        """The GDTFs there are. The one chosen stays chosen, and offered, while
        its file is gone or won't read: dropping to None would turn Apply into
        Remove, for no more than a file being saved again."""
        shown = self.gdtf_dropdown.value
        chosen = self._titles.get(shown)
        titles = self._library.titles()
        if chosen is not None and chosen not in titles.values():
            titles[chosen if shown in titles else shown] = chosen
        self._titles = titles

        options = (NO_FIXTURE, *titles)
        if tuple(self.gdtf_dropdown.options) != options:
            self.gdtf_dropdown.options = options
            said = self.said_as(chosen) or NO_FIXTURE
            set_value(self.gdtf_dropdown, said)

    def said_as(self, filename):
        """What the dropdown offers this file as, or None."""
        return next((t for t, name in self._titles.items() if name == filename), None)

    def offer_modes(self) -> None:
        """The chosen GDTF's modes, shown when there is a choice. Left as they
        are while its file is gone: it may be back."""
        filename = self._titles.get(self.gdtf_dropdown.value)
        if filename is not None and filename not in self._library.modes:
            return
        modes = tuple(self._library.modes.get(filename, ())) or ("",)
        if tuple(self.mode_dropdown.options) != modes:
            chosen = self.mode_dropdown.value
            self.mode_dropdown.options = modes
            set_value(self.mode_dropdown, chosen if chosen in modes else modes[0])
        self.mode_dropdown.visible = len(modes) > 1

    def pick(self, fixture) -> None:
        """Select a row's LEDs, with the dropdowns as they are patched."""
        row = self._rows.get(fixture)
        if row is None:
            return
        self._app.selection.select(row.led_ids)
        if fixture is UNASSIGNED:
            return
        filename, mode = fixture
        said = self.said_as(filename)
        if said is not None:
            set_value(self.gdtf_dropdown, said)
            self.offer_modes()
            if mode in self.mode_dropdown.options:
                set_value(self.mode_dropdown, mode)

    def render(self, state: MMState, mapped) -> None:
        """mapped: the ids of the LEDs in the map on show."""
        mapped = [int(led_id) for led_id in mapped]
        set_value(self.leds_text, state.selected_leds)
        self.summary.content = selection_line(state.selected_leds, set(mapped))
        chosen = len(ranges.parse_cached(state.selected_leds))
        self.clear_button.disabled = not state.selected_leds

        self.offer_gdtfs()
        self.offer_modes()
        filename = self._titles.get(self.gdtf_dropdown.value)
        gone = filename is not None and filename not in self._library.modes
        self.apply_button.label = (
            "GDTF can't be read" if gone else apply_label(chosen, filename is None)
        )
        self.apply_button.disabled = gone or not chosen

        self.refused.visible = bool(self._library.refused)
        self.refused.content = "\n\n".join(
            f"**Can't use:** {literal(why)}" for why in self._library.refused.values()
        )

        self.render_rows(state, mapped)

    def render_rows(self, state: MMState, mapped) -> None:
        wanted = {patch.fixture: patch.led_ids() for patch in state.patches}
        taken = {led_id for led_ids in wanted.values() for led_id in led_ids}
        rest = tuple(led_id for led_id in mapped if led_id not in taken)
        if rest:
            wanted[UNASSIGNED] = rest
        self.nothing.visible = not wanted

        every = [led_id for led_ids in wanted.values() for led_id in led_ids] + mapped
        span = (min(every), max(every)) if every else None

        # a row is only ever added at the end, so any other order starts again
        order = list(wanted)
        if list(self._rows) != order[: len(self._rows)]:
            for fixture in list(self._rows):
                self.remove_row(fixture)

        for fixture, led_ids in wanted.items():
            if fixture not in self._rows:
                self._rows[fixture] = self.add_row(fixture, led_ids, span)
            row = self._rows[fixture]
            row.led_ids = led_ids
            said = row_title(fixture, led_ids, self._library)
            if row.title.content != said:
                row.title.content = said
            if row.strip_from != (span, led_ids):
                row.strip.image = row_strip(led_ids, fixture is not UNASSIGNED, span)
                row.strip_from = (span, led_ids)

    def remove_row(self, fixture) -> None:
        for handle in reversed(self._rows.pop(fixture).handles):
            handle.remove()

    def add_row(self, fixture, led_ids, span) -> Row:
        assigned = fixture is not UNASSIGNED
        with self._assigned:
            row = Row(
                title=self._gui.add_markdown(
                    row_title(fixture, led_ids, self._library)
                ),
                strip=self._gui.add_image(row_strip(led_ids, assigned, span)),
                actions=self._gui.add_button_group(
                    "LEDs", (SELECT, REMOVE) if assigned else (SELECT,)
                ),
                strip_from=(span, led_ids),
                led_ids=led_ids,
            )
        row.handles = [row.title, row.strip, row.actions]

        @row.actions.on_click
        @from_a_person
        def _(event):
            if event.target.value == REMOVE:
                self._commands.later(self._app.fixtures.remove, row.led_ids)
            else:
                self._commands.later(self.pick, fixture)

        return row
