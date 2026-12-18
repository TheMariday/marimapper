"""The Fixtures tab, on the whole app: pick LEDs, give them a GDTF, download."""

import io
import zipfile
from types import SimpleNamespace

import pytest
from gdtf_files import a_gdtf, mode

from marimapper import gdtf
from marimapper.events import PipelineError
from marimapper.led import LedMap
from marimapper.ui import exports, fixture_panel
from marimapper.ui.custom_ui_elements import literal
from marimapper.ui.fixture_library import fixtures_directory
from marimapper.ui.patching import Patch

PIXEL = (gdtf.BUNDLED.name, "Standard mode")
PAR = "Me@Par@v1.gdtf"


@pytest.fixture
def panel(app):
    """The tab, with six LEDs mapped and a par with two modes in the folder."""
    a_gdtf(fixtures_directory() / PAR, modes=mode("4 channel") + mode("8 channel"))
    app.fixtures.library.refresh()
    app.state.name = "proj"
    app.mapping.leds_3d = LedMap.of(
        {led: (float(led), 0.0, 0.0) for led in range(6)},
        normals={led: (0.0, 0.0, 1.0) for led in range(6)},
    )
    app.render()
    return app.fixture_panel


def pressed(app, button, value=None):
    """Somebody presses it, and the loop gets to it."""
    if value is not None:
        button.value = value
    for callback in button._impl.update_cb:
        callback(SimpleNamespace(client=Browser(), target=button))
    app.tick()
    app.render()


def chosen(app, dropdown, value):
    dropdown.value = value
    for callback in dropdown._impl.update_cb:
        callback(SimpleNamespace(client=object(), target=dropdown))
    app.tick()
    app.render()


class Browser:
    def __init__(self):
        self.downloads = []

    def send_file_download(self, filename, content, save_immediately=False):
        self.downloads.append((filename, content))


def titles(panel) -> list:
    return [row.title.content for row in panel._rows.values()]


def test_with_nothing_assigned_every_led_is_under_no_fixture(app, panel):
    assert list(panel._rows) == [fixture_panel.UNASSIGNED]
    assert "6 LEDs: 0-5" in titles(panel)[0]
    assert "Not exported" in titles(panel)[0]


def test_apply_gives_the_selected_leds_the_gdtf_on_show(app, panel):
    app.state.selected_leds = "0-2"
    app.render()
    assert panel.apply_button.label == "Apply to 3 LEDs"

    pressed(app, panel.apply_button)

    assert app.state.patches == [Patch(*PIXEL, "0-2")]
    assert app.state.selected_leds == "", "ready to pick the next ones"
    assert "3 LEDs: 0-2" in titles(panel)[0]
    assert "3 LEDs: 3-5" in titles(panel)[1]


def test_nothing_selected_leaves_nothing_to_apply(app, panel):
    assert panel.apply_button.disabled
    assert panel.clear_button.disabled


def test_the_mode_is_asked_only_when_there_is_a_choice(app, panel):
    assert not panel.mode_dropdown.visible

    chosen(app, panel.gdtf_dropdown, "Me Par v1")
    assert panel.mode_dropdown.visible
    assert panel.mode_dropdown.options == ("4 channel", "8 channel")

    chosen(app, panel.mode_dropdown, "8 channel")
    app.state.selected_leds = "1"
    app.render()
    pressed(app, panel.apply_button)

    assert app.state.patches == [Patch(PAR, "8 channel", "1")]
    assert "Me Par v1, 8 channel" in titles(panel)[0]


def test_none_takes_the_fixture_off_the_selected_leds(app, panel):
    app.state.patches = [Patch(*PIXEL, "0-5")]
    app.state.selected_leds = "0-1"
    chosen(app, panel.gdtf_dropdown, fixture_panel.NO_FIXTURE)
    assert panel.apply_button.label == "Remove fixture from 2 LEDs"

    pressed(app, panel.apply_button)

    assert app.state.patches == [Patch(*PIXEL, "2-5")]
    assert app.state.selected_leds == ""


def test_a_row_s_select_picks_its_leds_and_shows_its_fixture(app, panel):
    app.state.patches = [Patch(PAR, "8 channel", "2-3")]
    app.render()

    pressed(app, panel._rows[PAR, "8 channel"].actions, fixture_panel.SELECT)

    assert app.state.selected_leds == "2-3"
    assert panel.gdtf_dropdown.value == "Me Par v1"
    assert panel.mode_dropdown.value == "8 channel"


def test_a_row_s_remove_takes_the_fixture_away(app, panel):
    app.state.patches = [Patch(*PIXEL, "0-1"), Patch(PAR, "4 channel", "2")]
    app.render()

    pressed(app, panel._rows[PIXEL].actions, fixture_panel.REMOVE)

    assert app.state.patches == [Patch(PAR, "4 channel", "2")]


def test_a_gdtf_gone_from_the_folder_is_said_and_stops_the_export(app, panel):
    app.state.patches = [Patch(PAR, "4 channel", "0")]
    (fixtures_directory() / PAR).unlink()
    app.fixtures.library.refresh()
    app.render()

    assert literal(f"{PAR} is not in the fixtures folder.") in titles(panel)[0]
    assert "Me Par v1" not in panel.gdtf_dropdown.options
    assert app.fixtures.models() == (), "its LEDs are drawn as spheres"
    with pytest.raises(PipelineError, match=f"Nothing exported. {PAR} is not in"):
        app.export(exports.MVR_KIND, Browser())


def test_saving_a_gdtf_again_leaves_it_chosen(app, panel):
    """Seen half-written it fell back to None, and Apply became Remove."""
    chosen(app, panel.gdtf_dropdown, "Me Par v1")
    chosen(app, panel.mode_dropdown, "8 channel")
    app.state.selected_leds = "0-1"
    path = fixtures_directory() / PAR
    whole = path.read_bytes()

    path.write_bytes(whole[:200])
    app.fixtures.library.refresh()
    app.render()

    assert panel.gdtf_dropdown.value == "Me Par v1"
    assert panel.apply_button.disabled
    pressed(app, panel.apply_button)
    assert app.state.patches == [], "there is nothing to apply"

    path.write_bytes(whole)
    app.fixtures.library.refresh()
    app.render()

    assert panel.apply_button.label == "Apply to 2 LEDs"
    assert panel.mode_dropdown.value == "8 channel"
    pressed(app, panel.apply_button)
    assert app.state.patches == [Patch(PAR, "8 channel", "0-1")]


def test_a_gdtf_taken_out_stops_being_offered_once_another_is_chosen(app, panel):
    chosen(app, panel.gdtf_dropdown, "Me Par v1")
    (fixtures_directory() / PAR).unlink()
    app.fixtures.library.refresh()
    app.render()
    assert "Me Par v1" in panel.gdtf_dropdown.options

    chosen(app, panel.gdtf_dropdown, panel.gdtf_dropdown.options[1])

    assert "Me Par v1" not in panel.gdtf_dropdown.options


def test_a_gdtf_gone_for_leds_out_of_the_map_doesn_t_stop_the_export(app, panel):
    app.state.patches = [Patch(*PIXEL, "0-5"), Patch("gone.gdtf", "RGB", "100-110")]
    browser = Browser()

    app.export(exports.MVR_KIND, browser)

    assert len(browser.downloads) == 1


def test_a_gdtf_gone_for_leds_between_those_in_the_map_stops_the_export(app, panel):
    """Out of the map, they still take its channels: without them every
    address after would be wrong, and nothing would say so."""
    app.mapping.leds_3d = LedMap.of({0: (0, 0, 0), 20: (1, 0, 0)})
    app.state.patches = [Patch(*PIXEL, "0,20"), Patch("wide.gdtf", "W", "1-4")]

    with pytest.raises(PipelineError, match="wide.gdtf is not in"):
        app.export(exports.MVR_KIND, Browser())


def test_names_are_shown_as_they_are():
    assert literal("a*b_c<d>") == "a&#42;b&#95;c&#60;d&#62;"
    for linked in ("me@par.gdtf", "www.par.com", "https://par"):
        assert linked not in literal(linked), "it became a link"


def test_a_file_that_won_t_do_is_named(app, panel):
    (fixtures_directory() / "bad.gdtf").write_text("not a zip")
    app.fixtures.library.refresh()
    app.render()

    assert panel.refused.visible
    assert literal("bad.gdtf") in panel.refused.content


def test_exporting_with_nothing_assigned_says_nothing_was(app, panel):
    browser = Browser()

    with pytest.raises(PipelineError, match="Nothing exported: no LEDs have a fix"):
        app.export(exports.MVR_KIND, browser)
    assert not browser.downloads


def test_only_leds_out_of_the_map_assigned_exports_nothing(app, panel):
    app.state.patches = [Patch(*PIXEL, "100-200")]

    with pytest.raises(PipelineError, match="none of the LEDs with a fixture"):
        app.export(exports.MVR_KIND, Browser())


@pytest.mark.parametrize(
    "assigned, said",
    [
        ("0-3", "Exported 4 of 6 LEDs. 2 have no fixture."),
        ("0-4,9", "Exported 5 of 6 LEDs. 1 has no fixture."),
        ("0-5", "Exported all 6 LEDs."),
    ],
)
def test_the_export_says_how_many_leds_are_in_it(app, panel, assigned, said):
    app.state.patches = [Patch(*PIXEL, assigned)]
    heard, browser = [], Browser()
    app.say = heard.append

    app.export(exports.MVR_KIND, browser)

    ((filename, content),) = browser.downloads
    assert filename.endswith("led_map.mvr")
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        assert gdtf.BUNDLED.name in archive.namelist()
    assert heard == [said]


def test_the_3d_view_is_handed_the_fixtures_and_the_same_ones_till_they_change(
    app, panel
):
    app.state.patches = [Patch(*PIXEL, "0-1"), Patch(PAR, "4 channel", "2")]

    models = app.fixtures.models()

    assert sorted(sorted(model.led_ids) for model in models) == [[0, 1], [2]]
    assert app.fixtures.models() is models

    app.fixtures.remove([0])
    assert app.fixtures.models() is not models


def test_a_box_is_read_from_where_its_browser_is_looking(app, panel):
    """Looking along +z from above the first two LEDs, 90 degrees each way."""
    camera = SimpleNamespace(
        position=(0.5, 0.0, -1.0), wxyz=(1.0, 0.0, 0.0, 0.0), fov=1.5708, aspect=1.0
    )

    app.box_dragged(
        SimpleNamespace(
            screen_min=(0.0, 0.0),
            screen_max=(1.0, 1.0),
            client=SimpleNamespace(camera=camera),
        )
    )
    app.tick()

    assert app.state.selected_leds == "0-1"


def test_a_wrong_range_is_explained_and_selects_nothing(app, panel):
    app.state.selected_leds = "0-"
    app.render()

    assert panel.apply_button.disabled
    assert panel.summary.content not in ("", fixture_panel.NO_LEDS)


def test_leds_selected_that_aren_t_in_the_map_are_counted():
    assert fixture_panel.selection_line("0-5", {0, 1, 2, 3}) == (
        "_6 LEDs selected, 2 not in the map_"
    )


def test_a_long_list_of_ranges_is_cut_at_a_comma():
    said = fixture_panel.shortened(",".join(str(n) for n in range(0, 200, 2)))

    kept, _, more = said.partition(" and ")
    assert len(said) < 80
    assert len(kept.split(",")) + int(more.split()[0]) == 100


def test_one_led_among_thousands_still_shows_on_its_strip():
    strip = fixture_panel.row_strip((2500,), True, (0, 9999))

    assert (strip[0] == fixture_panel.Color.FOUND).all(axis=1).sum() == 1


def test_opening_another_project_selects_nothing(app, panel):
    app.state.selected_leds = "0-2"

    app.projects.started("another")

    assert app.state.selected_leds == ""
