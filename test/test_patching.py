"""Which LEDs are which fixture, and the folder of GDTFs they come from."""

import os

import pytest
from gdtf_files import a_gdtf, mode

from marimapper import gdtf
from marimapper.ui import patching
from marimapper.ui.fixture_library import (
    FixtureLibrary,
    fixtures_directory,
    make_directory,
    title,
)
from marimapper.ui.patching import Patch

PAR, BAR = ("par.gdtf", "4 channel"), ("bar.gdtf", "RGB")


# ------------------------------------------------------------------- patches


def test_patching_leds_takes_them_from_what_they_were():
    patches = patching.patched([Patch(*PAR, "0-9")], [3, 4, 20], *BAR)

    assert patches == [Patch(*PAR, "0-2,5-9"), Patch(*BAR, "3-4,20")]


def test_the_same_fixture_again_joins_the_patch_there_is():
    patches = patching.patched([Patch(*PAR, "0-9")], range(10, 20), *PAR)

    assert patches == [Patch(*PAR, "0-19")]


def test_another_mode_of_a_gdtf_is_another_patch():
    patches = patching.patched([Patch(*PAR, "0-9")], [5], "par.gdtf", "8 channel")

    assert [patch.mode for patch in patches] == ["4 channel", "8 channel"]


def test_patching_no_leds_changes_nothing():
    assert patching.patched([Patch(*PAR, "0-9")], [], *BAR) == [Patch(*PAR, "0-9")]


def test_a_patch_with_every_led_taken_away_goes():
    patches = [Patch(*PAR, "0-9"), Patch(*BAR, "10-12")]

    assert patching.without(patches, range(0, 11)) == [Patch(*BAR, "11-12")]


def test_a_patch_of_nonsense_is_refused():
    with pytest.raises(ValueError):
        Patch(*PAR, "all of them")


# ---------------------------------------------------------------- the folder


def in_the_folder(filename, **written):
    return a_gdtf(fixtures_directory() / filename, **written)


def test_the_bundled_pixel_is_there_with_no_folder():
    library = FixtureLibrary()

    assert list(library.modes) == [gdtf.BUNDLED.name]


def test_the_folder_is_made_to_put_files_in():
    make_directory()
    make_directory()  # and left alone if it is there

    assert fixtures_directory().is_dir()


def test_a_folder_that_can_t_be_made_doesn_t_stop_marimapper():
    fixtures_directory().parent.mkdir(parents=True, exist_ok=True)
    fixtures_directory().write_text("a file in its way")

    make_directory()

    assert list(FixtureLibrary().modes) == [gdtf.BUNDLED.name]


def test_a_file_dropped_in_the_folder_appears_and_one_taken_out_goes():
    library = FixtureLibrary()
    path = in_the_folder("Me@Par@v1.gdtf")

    assert library.refresh() is True
    assert library.find("Me@Par@v1.gdtf", "Standard").footprint == 4
    assert library.refresh() is False, "nothing has changed since"

    path.unlink()
    assert library.refresh() is True
    assert library.find("Me@Par@v1.gdtf", "Standard") is None


def test_a_file_changed_is_read_again():
    path = in_the_folder("par.gdtf")
    library = FixtureLibrary()
    was = library.find("par.gdtf", "Standard")

    in_the_folder("par.gdtf", modes=mode("Standard") + mode("Other"))
    os.utime(path, (1, 1))  # a clock too coarse to tell is not this test's

    assert library.refresh() is True
    assert list(library.modes["par.gdtf"]) == ["Standard", "Other"]
    assert library.find("par.gdtf", "Standard") != was, "its model may be new too"


def test_a_file_that_won_t_do_is_refused_by_name_and_the_rest_offered():
    in_the_folder("good.gdtf")
    (fixtures_directory() / "bad.gdtf").write_text("not a zip")
    (fixtures_directory() / "readme.txt").write_text("not for us")

    library = FixtureLibrary()

    assert list(library.modes) == [gdtf.BUNDLED.name, "good.gdtf"]
    assert list(library.refused) == ["bad.gdtf"]


def test_the_dropdown_s_names_read_as_names():
    assert title("Robe@Robin_600@v1.2.gdtf") == "Robe Robin 600 v1.2"


def test_two_files_that_would_read_the_same_keep_their_file_names():
    in_the_folder("Me@Par_64.gdtf")
    in_the_folder("Me_Par_64.gdtf")

    titles = FixtureLibrary().titles()

    assert titles["Me@Par_64.gdtf"] == "Me@Par_64.gdtf"
    assert titles["Me_Par_64.gdtf"] == "Me_Par_64.gdtf"
    assert "Me Par 64" not in titles


def test_resolved_is_only_what_the_folder_has():
    in_the_folder("par.gdtf", modes=mode("4 channel"))
    library = FixtureLibrary()
    patches = [Patch(*PAR, "0-1"), Patch(*BAR, "2"), Patch("par.gdtf", "gone", "3")]

    assert list(patching.resolved(patches, library)) == [0, 1]
    assert patching.missing(patches, library) == patches[1:]
