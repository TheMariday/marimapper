"""The map as an MVR scene: a fixture per LED given one, where it is and facing
its way.

What matters is what a lighting desk reads back: each pixel's place in mm on
MVR's z-up axes, its beam along the LED's normal, its DMX address, and the
GDTF file it names being in the zip beside it.
"""

import io
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy as np
import pytest

from marimapper import gdtf, mvr
from marimapper.led import LedMap, facing


PIXEL = gdtf.read(gdtf.BUNDLED)["Standard mode"]


def a_fixture(filename="rgbw.gdtf", footprint=4) -> gdtf.FixtureType:
    """One that is never opened: only its name and width matter here."""
    return gdtf.FixtureType(Path(filename), "Standard", footprint)


def a_map(*leds) -> LedMap:
    """(led id, position, normal) for each LED."""
    return LedMap.of(
        {led_id: position for led_id, position, _ in leds},
        normals={led_id: normal for led_id, _, normal in leds},
    )


def opened(content: bytes) -> tuple[dict, ET.Element]:
    """The zip's files, by name, and its scene."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    return files, ET.fromstring(files[mvr.SCENE_FILE])


def fixtures(scene: ET.Element) -> list:
    return scene.findall("./Scene/Layers/Layer/ChildList/Fixture")


def matrix_of(fixture: ET.Element) -> tuple[np.ndarray, np.ndarray]:
    """The rotation, its columns where the fixture's axes point, and the offset."""
    text = fixture.find("Matrix").text
    columns = [
        [float(value) for value in group.split(",")]
        for group in text.strip("{}").split("}{")
    ]
    return np.column_stack(columns[:3]), np.array(columns[3])


def all_pixels(leds: LedMap) -> dict:
    return {int(led_id): PIXEL for led_id in leds.ids}


def exported(leds: LedMap, project="proj") -> tuple[dict, ET.Element]:
    """Every LED as the bundled pixel."""
    return opened(mvr.mvr_file(leds, project, all_pixels(leds)))


# --------------------------------------------------------------- addresses


def test_rgb_pixels_fill_each_universe_with_whole_pixels():
    found = mvr.addresses(range(341), dict.fromkeys(range(341), PIXEL))

    assert found[0] == 1  # universe 1, address 1
    assert found[1] == 4
    assert found[169] == 508  # the last whole pixel in universe 1: 508-510
    assert found[170] == 513  # universe 2, rather than split over 511-513
    assert found[340] == 1025  # universe 3, address 1


def test_fixtures_of_different_widths_are_packed_in_led_order():
    wide, narrow = a_fixture(footprint=4), a_fixture(footprint=2)

    found = mvr.addresses(range(4), {0: wide, 1: PIXEL, 2: narrow, 3: wide})

    assert found == {0: 1, 1: 5, 2: 8, 3: 10}


def test_a_wide_fixture_that_won_t_fit_starts_the_next_universe():
    found = mvr.addresses([0, 1, 2], dict.fromkeys(range(3), a_fixture(footprint=200)))

    assert found == {0: 1, 1: 201, 2: 513}


def test_an_led_with_no_fixture_keeps_three_channels():
    """It is left out of the file, not off the strip."""
    found = mvr.addresses([0, 1, 2], {2: a_fixture(footprint=8)})

    assert found[2] == 7


def test_an_led_the_map_is_missing_keeps_as_many_as_the_one_before():
    found = mvr.addresses([0, 3], {0: a_fixture(footprint=4), 3: PIXEL})

    assert found[3] == 13


def test_a_missing_led_given_a_fixture_keeps_what_that_takes():
    """Patched by typing a range over the gap."""
    found = mvr.addresses([0, 2], {0: PIXEL, 1: a_fixture(footprint=10), 2: PIXEL})

    assert found[2] == 14


def test_no_leds_have_no_addresses():
    assert mvr.addresses([], {}) == {}


# ------------------------------------------------------------ where it goes


def test_positions_are_turned_z_up_and_given_in_mm():
    """marimapper is y-up with +z towards the camera; MVR is z-up with +y away."""
    leds = a_map((0, (1.0, 2.0, 3.0), (0, 0, 1)))

    _, scene = exported(leds)
    _, offset = matrix_of(fixtures(scene)[0])

    assert offset == pytest.approx([25.0, -75.0, 50.0])


@pytest.mark.parametrize(
    "normal",
    [
        (0, 0, 1),  # towards the first camera
        (0, 1, 0),  # up
        (0, -1, 0),  # down
        (1, 0, 0),
        (0.3, -0.5, 0.8),
    ],
)
def test_each_beam_points_along_its_led_s_normal(normal):
    """A GDTF beam shines down its fixture's -z."""
    leds = a_map((0, (0, 0, 0), normal))

    _, scene = exported(leds)
    rotation, _ = matrix_of(fixtures(scene)[0])

    expected = mvr.mvr_axes(np.array(normal, dtype=float))
    expected /= np.linalg.norm(expected)
    assert -rotation[:, 2] == pytest.approx(expected, abs=1e-6)
    # a turn, not a stretch or a mirror
    assert rotation.T @ rotation == pytest.approx(np.eye(3), abs=1e-6)
    assert np.linalg.det(rotation) == pytest.approx(1.0, abs=1e-6)


@pytest.mark.parametrize(
    "along, x_axis",
    [
        ((1, 0, 0), (1, 0, 0)),
        ((-1, 0, 0), (-1, 0, 0)),
        ((0, 1, 0), (0, 0, 1)),  # up the scene is MVR's z
    ],
)
def test_each_fixture_s_x_lies_the_way_its_led_does(along, x_axis):
    """The roll is the LED's: a rectangular pixel lies along its strip."""
    leds = a_map((0, (0, 0, 0), (0, 0, 1))).changed(
        orientations=np.array([facing((0, 0, 1), along)])
    )

    _, scene = exported(leds)
    rotation, _ = matrix_of(fixtures(scene)[0])

    assert rotation[:, 0] == pytest.approx(x_axis, abs=1e-6)
    assert np.linalg.det(rotation) == pytest.approx(1.0, abs=1e-6)


def test_a_pixel_facing_down_hangs_as_gdtf_draws_it():
    """Facing the floor and lying along the map's x: MVR's own axes."""
    leds = a_map((0, (0, 0, 0), (0, -1, 0)))

    _, scene = exported(leds)
    rotation, _ = matrix_of(fixtures(scene)[0])

    assert rotation == pytest.approx(np.eye(3), abs=1e-6)


def test_an_led_with_no_normal_faces_the_first_camera():
    leds = a_map((0, (0, 0, 0), (0, 0, 0)))

    _, scene = exported(leds)
    rotation, _ = matrix_of(fixtures(scene)[0])

    assert -rotation[:, 2] == pytest.approx([0.0, -1.0, 0.0])


# ---------------------------------------------------------------- the file


def test_the_scene_names_the_gdtf_that_is_in_the_zip_beside_it():
    files, scene = exported(a_map((0, (0, 0, 0), (0, 0, 1))))
    fixture = fixtures(scene)[0]

    spec = fixture.find("GDTFSpec").text
    assert spec == gdtf.BUNDLED.name
    assert files[spec] == gdtf.BUNDLED.read_bytes()
    assert fixture.find("GDTFMode").text == "Standard mode"


def test_the_scene_says_what_made_it():
    _, scene = exported(a_map((0, (0, 0, 0), (0, 0, 1))))

    assert scene.tag == "GeneralSceneDescription"
    assert (scene.get("verMajor"), scene.get("verMinor")) == ("1", "6")
    assert scene.get("provider") == "MariMapper"
    assert scene.get("providerVersion")


def test_each_led_is_a_fixture_named_and_numbered_by_its_id():
    leds = a_map((3, (0, 0, 0), (0, 0, 1)), (7, (1, 0, 0), (0, 0, 1)))

    _, scene = exported(leds)

    assert [f.get("name") for f in fixtures(scene)] == ["LED 3", "LED 7"]
    assert [f.find("FixtureID").text for f in fixtures(scene)] == ["3", "7"]
    assert scene.find("./Scene/Layers/Layer").get("name") == "proj"


def test_exporting_again_gives_the_same_fixtures():
    """So a desk re-importing the scene updates the fixtures it has."""
    leds = a_map((0, (0, 0, 0), (0, 0, 1)), (1, (1, 0, 0), (0, 0, 1)))

    first = [f.get("uuid") for f in fixtures(exported(leds)[1])]
    again = [f.get("uuid") for f in fixtures(exported(leds)[1])]
    other = [f.get("uuid") for f in fixtures(exported(leds, "other")[1])]

    assert first == again
    assert len(set(first)) == 2
    assert not set(first) & set(other)


def test_an_led_with_no_fixture_is_left_out():
    leds = a_map((0, (0, 0, 0), (0, 0, 1)), (1, (1, 0, 0), (0, 0, 1)))

    _, scene = opened(mvr.mvr_file(leds, "proj", {1: PIXEL}))

    assert [f.get("name") for f in fixtures(scene)] == ["LED 1"]
    assert fixtures(scene)[0].find("./Addresses/Address").text == "4"


def test_every_gdtf_used_is_in_the_zip_once_and_no_others(tmp_path):
    mine = tmp_path / "Me@RGBW@v1.gdtf"
    mine.write_bytes(b"a gdtf")
    unused = tmp_path / "unused.gdtf"  # patched, but only where the map isn't
    rgbw = a_fixture(mine)
    leds = a_map(*((i, (i, 0, 0), (0, 0, 1)) for i in range(4)))

    files, scene = opened(
        mvr.mvr_file(leds, "proj", {0: rgbw, 1: PIXEL, 2: rgbw, 40: a_fixture(unused)})
    )

    assert set(files) == {mvr.SCENE_FILE, "Me@RGBW@v1.gdtf", gdtf.BUNDLED.name}
    assert files["Me@RGBW@v1.gdtf"] == b"a gdtf"
    named = [f.find("GDTFSpec").text for f in fixtures(scene)]
    assert named == ["Me@RGBW@v1.gdtf", gdtf.BUNDLED.name, "Me@RGBW@v1.gdtf"]
