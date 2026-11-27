"""Which flat view is chosen, and what the 2D map export writes for it."""

import numpy as np
import pytest

from marimapper.led import LED3D
from marimapper.ui import exports, flat_views
from marimapper.ui.state import MMState


def a_state() -> MMState:
    state = MMState()
    state.name = "proj"
    return state


def exporting(state: MMState, leds: list) -> MMState:
    """As the app has it once this map has landed."""
    state.reconstructed_count = len(leds)
    return state


def test_none_and_the_three_axes_are_always_on_offer():
    assert list(flat_views.CHOICES.values()) == ["None", "X", "Y", "Z"]


def test_a_new_project_shows_no_shadow():
    assert a_state().chosen_view() == "none"


def test_the_choice_is_saved_with_the_project():
    state = a_state()
    state.flat_view = "x"

    loaded = MMState()
    loaded.load_json(state.to_json())

    assert loaded.flat_view == "x"


# ---------------------------------------------- the 2D map export


def led_at(led_id: int, position) -> LED3D:
    led = LED3D(led_id)
    led.point.position = np.array(position, dtype=float)
    return led


def rows(download) -> list:
    lines = download.content.decode().splitlines()
    assert lines[0] == "index,u,v"
    return [
        (int(i), float(u), float(v)) for i, u, v in (r.split(",") for r in lines[1:])
    ]


def test_none_chosen_has_nothing_to_export():
    state = a_state()

    leds = [led_at(0, (1, 1, 1))]
    exporting(state, leds)

    with pytest.raises(exports.NothingToExport, match="Choose a view"):
        exports.build(exports.MAP_2D_KIND, state, leds, 0)


def test_along_y_is_written_from_0_to_1():
    leds = [led_at(0, (0, 5, 0)), led_at(1, (4, 9, 2))]
    state = a_state()
    state.flat_view = "y"

    exporting(state, leds)
    download = exports.build(exports.MAP_2D_KIND, state, leds, 0)

    assert download.filename == "led_map_2d_y.csv"
    assert rows(download) == [(0, 0.0, 0.25), (1, 1.0, 0.75)]


def test_along_z_puts_up_at_the_top():
    leds = [led_at(0, (1, 1, 1)), led_at(1, (1, 5, 1))]
    state = a_state()
    state.flat_view = "z"

    exporting(state, leds)
    download = exports.build(exports.MAP_2D_KIND, state, leds, 0)

    assert download.filename == "led_map_2d_z.csv"
    (_, _, low_v), (_, _, high_v) = rows(download)
    assert high_v < low_v  # the higher LED is nearer the top of the picture


def test_no_map_means_no_2d_map():
    with pytest.raises(exports.NothingToExport):
        exports.build(exports.MAP_2D_KIND, a_state(), [], 0)


# ---------------------------------------------- the export button


def test_the_2d_map_button_is_greyed_out_with_none_chosen(app):
    app.state.reconstructed_count = 2
    app.state.flat_view = "none"
    app.render()
    assert app.sidebar.export_2d_map_button.disabled

    app.state.flat_view = "x"
    app.render()
    assert not app.sidebar.export_2d_map_button.disabled


def test_the_2d_map_button_says_which_view_it_writes(app):
    app.render()
    assert app.sidebar.export_2d_map_button.label == "2D Map (csv)"

    app.state.flat_view = "z"
    app.render()
    assert app.sidebar.export_2d_map_button.label == "2D Map Z (csv)"


def test_the_view_is_chosen_under_export_only(app):
    assert not hasattr(app.sidebar.reconstruction, "view_picker")
    assert app.sidebar.export_view_picker.dropdown.value == "None"


def test_the_rule_is_written_once():
    state = a_state()
    assert state.why_not_export_2d() == "Nothing has been reconstructed yet."

    state.reconstructed_count = 3
    assert state.why_not_export_2d() == "Choose a view to export first."

    state.flat_view = "y"
    assert state.why_not_export_2d() == ""


def test_an_old_camera_choice_falls_back_to_none():
    """A project saved while cameras were on offer."""
    state = a_state()
    state.flat_view = "camera:2"

    assert state.chosen_view() == "none"
