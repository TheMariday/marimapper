from dataclasses import replace

import pytest

from marimapper.ui.scan_list import DELETE, DISABLE, ScanList, describe
from marimapper.ui.state import Detection, MMState, Scan


def a_scan(view_id=0, found=0, **changes):
    """A scan that saw `found` LEDs, wherever it saw them."""
    detections = [Detection(i, 0.5, 0.5) for i in range(found)]
    named = Scan(view_id=view_id, label=f"Scan {view_id}", detections=detections)
    return replace(named, **changes)


def test_a_label_replaces_the_default_name():
    assert describe(a_scan(2, label="front wall")) == "front wall"


def test_the_led_count_comes_from_what_was_seen():
    assert describe(a_scan(2, found=15, scan_range="0-20")) == "Scan 2 (15 LEDs, 0-20)"
    assert describe(a_scan(2, found=15, scan_range="0-20", label="roof")) == (
        "roof (15 LEDs, 0-20)"
    )


def test_a_scan_that_saw_nothing_does_not_claim_zero_leds():
    assert describe(a_scan(2, found=0)) == "Scan 2"


def test_the_row_says_what_the_scan_swept():
    """Every strip is drawn across the same extent now, so a short strip is
    short because the scan was -- and this is where you read which."""
    assert describe(a_scan(2, found=3, scan_range="0-100,200-300")) == (
        "Scan 2 (3 LEDs, 0-100,200-300)"
    )


def test_a_scan_that_swept_nothing_and_saw_nothing_just_has_a_name():
    assert describe(a_scan(2)) == "Scan 2"


def test_active_scans_excludes_the_ones_switched_off():
    state = MMState()
    state.scans = [a_scan(0), a_scan(1, enabled=False), a_scan(2)]

    assert [scan.view_id for scan in state.active_scans()] == [0, 2]


# ----------------------------------------- the strip the row carries


def test_the_strip_shows_what_was_missed_as_well_as_what_was_found():
    """The only place a scan says which LEDs it did not see."""
    import numpy as np
    from marimapper.ui.scan_list import strip_for
    from marimapper.ui.ui_style import Color

    # asked for 0-3, saw 0 and 1
    scan = replace(a_scan(0, found=2), scan_range="0-3")
    strip = strip_for(scan)

    shades = {tuple(strip[0, column]) for column in range(strip.shape[1])}
    assert any(np.allclose(s, Color.FOUND, atol=60) for s in shades), "nothing found"
    assert any(np.allclose(s, Color.MISSED, atol=60) for s in shades), "nothing missed"


def test_a_scan_with_no_range_still_draws_what_it_saw():
    """Imported scans, and any taken before the range was recorded."""
    from marimapper.ui.scan_list import strip_for

    strip = strip_for(a_scan(0, found=4))

    assert strip.shape[0] > 0 and strip.shape[1] > 0


# ------------------------------------------- one scale across all the rows


def a_state(*scans_in) -> MMState:
    state = MMState()
    state.scans = list(scans_in)
    return state


def width_of(scan, span):
    """The unstretched strip, which is one column per LED of the span."""
    from marimapper.ui.custom_ui_elements import progress_image
    from marimapper.ui import ranges

    asked = ranges.selection(scan.scan_range) or sorted(
        {d.led_id for d in scan.detections}
    )
    seen = {d.led_id for d in scan.detections}
    return progress_image(asked, {led: led in seen for led in asked}, span).shape[1]


def test_every_row_is_drawn_across_the_same_extent():
    """The whole point: a scan of a tenth of the strip looks like a tenth."""
    from marimapper.ui import scans as scans_module

    small = replace(a_scan(0, found=2), scan_range="0-100")
    large = replace(a_scan(1, found=2), scan_range="0-1600")
    span = scans_module.span(a_state(small, large))

    assert width_of(small, span) == width_of(large, span)


def test_a_scan_takes_the_share_of_the_width_it_swept():
    from marimapper.ui.custom_ui_elements import progress_image
    from marimapper.ui.ui_style import Color
    from marimapper.ui import ranges

    import numpy as np

    asked = ranges.selection("0-99")
    strip = progress_image(asked, {led: True for led in asked}, (0, 999))[0]

    skipped = np.array(Color.SKIPPED)
    its_own = sum(
        1
        for column in strip
        if not (
            np.allclose(column, skipped, atol=2)
            or np.allclose(column, np.round(skipped * 0.8), atol=2)
        )
    )

    assert strip.shape[0] == 1000, "it was not drawn across the span"
    assert its_own == 100, "it did not take a tenth of it"


def test_a_strip_with_no_span_still_fills_itself():
    """Scan control draws its own, and is not part of the shared scale."""
    from marimapper.ui.custom_ui_elements import progress_image

    assert progress_image([0, 1, 2], {}).shape[1] == 3


def test_leds_outside_the_span_are_not_drawn():
    """A span is somebody else's extent and may not reach this scan."""
    from marimapper.ui.custom_ui_elements import progress_image

    strip = progress_image([0, 1, 900], {}, (0, 9))

    assert strip.shape[1] == 10, "it grew to fit an LED it was not drawn for"


# ------------------------------------------------- what a row is made of


class Recorded:
    def __init__(self, kind, label=None, value=None, image=None, options=()):
        self.kind = kind
        self.label = label
        self.content = label  # a markdown's text
        self.value = value
        self.image = image
        self.options = tuple(options)
        self.visible = True
        self.removed = False
        self.clicked = []  # what on_click was given

    def on_update(self, handler):
        return handler

    def on_click(self, handler):
        self.clicked.append(handler)
        return handler

    def press(self, option):
        """Somebody pressing one of a button group's buttons."""
        from types import SimpleNamespace

        self.value = option
        for handler in self.clicked:
            handler(SimpleNamespace(client=object(), target=self))

    def remove(self):
        self.removed = True


class RecordingGui:
    """Enough of viser's gui to see what a row is built out of."""

    def __init__(self):
        self.made = []

    def _made(self, widget):
        self.made.append(widget)
        return widget

    def add_markdown(self, content):
        return self._made(Recorded("markdown", content))

    def add_checkbox(self, label, value, **kwargs):
        return self._made(Recorded("checkbox", label, value))

    def add_image(self, image, **kwargs):
        return self._made(Recorded("image", image=image))

    def add_button(self, label, **kwargs):
        return self._made(Recorded("button", label))

    def add_button_group(self, label, options, **kwargs):
        return self._made(Recorded("buttons", label, options=options))


class Container:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def a_list():
    gui = RecordingGui()
    return ScanList(gui, Container(), commands=None, app=None), gui


def a_row(scan):
    rows, gui = a_list()
    rows.render(a_state(scan))
    return gui.made


def test_the_name_is_not_squeezed_into_the_checkbox():
    """It was the checkbox's label, and a long one wrapped into the sliver
    of width the checkbox left over."""
    made = a_row(replace(a_scan(0, found=813), label="led_map_2d_1"))

    names = [w for w in made if w.kind == "markdown" and "led_map_2d_1" in w.label]
    assert names, "the scan's name is not on a line of its own"


def test_a_row_s_buttons_share_one_small_line():
    """viser's buttons are always full width; a group's are compact."""
    made = a_row(replace(a_scan(0, found=813), label="led_map_2d_1"))

    (buttons,) = [w for w in made if w.kind == "buttons"]
    assert buttons.options == (DISABLE, DELETE)
    assert not [w for w in made if w.kind in ("button", "checkbox")]


@pytest.mark.parametrize(
    "enabled, reconstructed, left_out, said",
    [
        (True, {0}, set(), "Reconstructed"),
        (True, set(), {0}, "Unreconstructible"),
        (True, set(), set(), "Not reconstructed yet"),
        (False, {0}, set(), "Disabled"),
    ],
)
def test_a_row_says_whether_its_camera_is_in_the_map(
    enabled, reconstructed, left_out, said
):
    from marimapper.ui.scan_list import status

    scan = replace(a_scan(0, found=3), enabled=enabled)

    assert said in status(scan, reconstructed, left_out)


@pytest.mark.parametrize(
    "enabled, reconstructed, left_out, camera",
    [
        (True, {0}, set(), "PLACED_COLOR"),
        (True, set(), {0}, "UNPLACEABLE_COLOR"),
        (False, {0}, set(), "DISABLED_COLOR"),
    ],
)
def test_a_row_s_whole_line_is_in_its_camera_s_colour(
    enabled, reconstructed, left_out, camera
):
    """So a red camera in the 3D view is the row that says Unreconstructible."""
    from marimapper import scene
    from marimapper.ui.scan_list import title
    from marimapper.ui.ui_style import hex_color

    scan = replace(a_scan(0, found=3), enabled=enabled)
    colour = getattr(scene, camera)

    line = title(scan, reconstructed, left_out)

    assert line.startswith(f'<span style="color: {hex_color(colour)}"><strong>Scan 0')
    assert line.endswith("</span>")


def test_a_row_not_reconstructed_yet_is_in_the_panel_s_colour():
    from marimapper.ui.scan_list import title

    assert "color" not in title(a_scan(0, found=3))


def test_a_row_still_has_its_strip_and_its_delete():
    made = a_row(a_scan(0, found=3))

    assert [w for w in made if w.kind == "image"], "no strip"
    assert [w for w in made if w.kind == "buttons" and "Delete" in w.options]


# ------------------------------------------ rows are changed, not rebuilt


def shown(gui) -> list:
    return [w for w in gui.made if not w.removed]


def test_turning_a_scan_off_changes_its_row_in_place():
    """Rebuilding every row on a toggle could leave viser showing none."""
    from marimapper.ui.scan_list import DISABLED

    rows, gui = a_list()
    state = a_state(a_scan(0, found=3), a_scan(1, found=3))
    rows.render(state)
    before = shown(gui)

    state.scans = [replace(state.scans[0], enabled=False), state.scans[1]]
    rows.render(state)

    assert shown(gui) == before, "the rows were made again"
    first = rows._rows[0]
    assert first.actions.options == ("Enable", "Delete")
    assert DISABLED in first.title.content


def test_the_status_ends_the_scan_s_name():
    from marimapper.ui.scan_list import POOR_OVERLAP, RECONSTRUCTED

    rows, _gui = a_list()
    state = a_state(a_scan(0, found=3), a_scan(1, found=3))

    rows.render(state, reconstructed={0}, left_out={1})

    assert "<strong>Scan 0 (3 LEDs)</strong><br>" + RECONSTRUCTED in (
        rows._rows[0].title.content
    )
    assert POOR_OVERLAP in rows._rows[1].title.content


def test_a_scan_left_out_despite_good_overlap_is_red():
    from marimapper.palette import GOOD_OVERLAP
    from marimapper.ui.scan_list import UNRECONSTRUCTIBLE

    rows, _gui = a_list()
    state = a_state(a_scan(0, found=GOOD_OVERLAP), a_scan(1, found=GOOD_OVERLAP))

    rows.render(state, reconstructed={0}, left_out={1})

    assert UNRECONSTRUCTIBLE in rows._rows[1].title.content


def test_deleting_a_scan_takes_only_its_own_row():
    rows, gui = a_list()
    state = a_state(a_scan(0, found=3), a_scan(1, found=3))
    rows.render(state)
    second = rows._rows[1].handles

    state.scans = [state.scans[1]]
    rows.render(state)

    assert list(rows._rows) == [1]
    assert all(not handle.removed for handle in second)
    assert len([w for w in gui.made if w.removed]) == 3, "one row's three widgets"


def test_a_new_scan_joins_the_end_and_rescales_the_others():
    """Every strip is drawn across the span, so one arriving redraws all."""
    rows, _gui = a_list()
    state = a_state(replace(a_scan(0, found=2), scan_range="0-100"))
    rows.render(state)
    first_strip = rows._rows[0].strip.image

    state.scans = state.scans + [replace(a_scan(1, found=2), scan_range="0-1600")]
    rows.render(state)

    assert list(rows._rows) == [0, 1]
    assert rows._rows[0].strip.image is not first_strip


def test_nothing_changed_sends_nothing():
    rows, gui = a_list()
    state = a_state(a_scan(0, found=3))
    rows.render(state)
    strip = rows._rows[0].strip.image

    rows.render(state)

    assert rows._rows[0].strip.image is strip
    assert len(gui.made) == 1 + 3, "the 'no scans' line and one row"


def test_another_project_s_scans_in_another_order_are_drawn_in_theirs():
    rows, _gui = a_list()
    rows.render(a_state(a_scan(0), a_scan(1)))

    rows.render(a_state(a_scan(5), a_scan(0)))

    assert list(rows._rows) == [5, 0]


def test_no_scans_says_so_and_stops_saying_it():
    from marimapper.ui.scan_list import NO_SCANS

    rows, _gui = a_list()
    rows.render(a_state())
    assert rows._none.content == NO_SCANS and rows._none.visible

    rows.render(a_state(a_scan(0)))
    assert rows._none.visible is False


# ------------------------------------------------- what a row's buttons do


def a_wired_row(scan, monkeypatch):
    """A row whose buttons reach a command queue; what Delete would ask."""
    from types import SimpleNamespace

    from marimapper.ui import scan_list
    from marimapper.ui.commands import CommandQueue

    asked = []
    monkeypatch.setattr(
        scan_list,
        "get_confirmation",
        lambda client, message, yes_lambda: asked.append((message, yes_lambda)),
    )
    commands = CommandQueue()

    def nothing(*args, **kwargs):
        pass

    app = SimpleNamespace(scanning=SimpleNamespace(update=nothing, delete=nothing))
    gui = RecordingGui()
    rows = ScanList(gui, Container(), commands=commands, app=app)
    rows.render(a_state(scan))
    return rows._rows[scan.view_id].actions, commands, asked


def queued(commands) -> list:
    return [(call.args, call.keywords) for call in commands.drain()]


@pytest.mark.parametrize(
    "enabled, pressed, turns_it", [(True, "Disable", False), (False, "Enable", True)]
)
def test_turning_a_scan_off_and_on(monkeypatch, enabled, pressed, turns_it):
    buttons, commands, _asked = a_wired_row(
        replace(a_scan(4, found=3), enabled=enabled), monkeypatch
    )

    buttons.press(pressed)

    assert queued(commands) == [((4,), {"enabled": turns_it})]


def test_the_button_does_what_it_said_when_pressed_twice(monkeypatch):
    """A second press before the row redraws must not turn it back on."""
    buttons, commands, _asked = a_wired_row(a_scan(4, found=3), monkeypatch)

    buttons.press("Disable")
    buttons.press("Disable")

    assert queued(commands) == [((4,), {"enabled": False})] * 2


def test_delete_asks_first_and_deletes_only_on_yes(monkeypatch):
    buttons, commands, asked = a_wired_row(a_scan(4, found=3), monkeypatch)

    buttons.press("Delete")

    assert queued(commands) == [], "deleted without asking"
    ((message, yes),) = asked
    assert message == "Delete Scan 4?"
    yes()
    assert queued(commands) == [((4,), {})]


# ------------------------------------------------------- each scan's error


def test_scans_are_judged_against_the_median():
    from marimapper.ui.scan_list import error_ratings

    errors = {0: 0.0005, 1: 0.0005, 2: 0.0005, 3: 0.0011, 4: 0.0019}

    assert error_ratings(errors) == {
        0: "",
        1: "",
        2: "",
        3: "poor",
        4: "bad",
    }


def test_too_few_scans_are_not_judged():
    from marimapper.ui.scan_list import error_ratings

    assert error_ratings({0: 0.0005, 1: 0.01}) == {0: "", 1: ""}


def test_a_placed_scan_s_row_ends_with_its_error():
    from marimapper.ui.scan_list import title

    line = title(a_scan(0, found=3), reconstructed={0}, error=0.00051)

    assert line.endswith(" · error 0.05%</span>")


def test_a_scan_that_stands_out_says_so_in_its_colour():
    from marimapper import palette
    from marimapper.ui.scan_list import title
    from marimapper.ui.ui_style import hex_color

    line = title(a_scan(0, found=3), reconstructed={0}, error=0.0019, rating="bad")

    assert "error 0.19%, bad" in line
    assert hex_color(palette.RED) in line


def test_only_a_placed_scan_shows_an_error():
    from marimapper.ui.scan_list import title

    assert "error" not in title(a_scan(0, found=3), left_out={0}, error=0.001)
    assert "error" not in title(a_scan(0, found=3), error=0.001), "not yet"
