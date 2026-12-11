"""The map as an MVR scene: a fixture per LED, where it is and facing its way.

What matters is what a lighting desk reads back: each pixel's place in mm on
MVR's z-up axes, its beam along the LED's normal, its DMX address, and the
GDTF file it names being in the zip beside it.
"""

import io
import xml.etree.ElementTree as ET
import zipfile

import numpy as np
import pytest

from marimapper import mvr
from marimapper.led import LedMap, facing
from marimapper.ui import exports
from marimapper.ui.state import MMState


@pytest.fixture(autouse=True)
def the_default_pixel():
    """--gdtf sets the type for the whole run: each test starts from the default."""
    mvr.use_fixture_type(None)
    yield
    mvr.use_fixture_type(None)


def a_gdtf(where, offsets=("1", "2", "3"), modes=("Standard",), breaks=None):
    """A GDTF file with a channel at each offset, in every mode named."""
    breaks = breaks or ["1"] * len(offsets)
    channels = "".join(
        f'<DMXChannel DMXBreak="{dmx_break}" Offset="{offset}"/>'
        for offset, dmx_break in zip(offsets, breaks, strict=True)
    )
    modes_xml = "".join(
        f'<DMXMode Name="{name}"><DMXChannels>{channels}</DMXChannels></DMXMode>'
        for name in modes
    )
    with zipfile.ZipFile(where, "w") as archive:
        archive.writestr(
            "description.xml",
            f'<GDTF DataVersion="1.2"><FixtureType><DMXModes>{modes_xml}'
            "</DMXModes></FixtureType></GDTF>",
        )
    return where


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


# ------------------------------------------------------------- the fixture type


def test_the_bundled_pixel_is_three_channels_of_rgb():
    pixel = mvr.read_gdtf(mvr.DEFAULT_GDTF)

    assert pixel.mode == "Standard mode"
    assert pixel.footprint == 3
    assert pixel.per_universe == 170


def test_the_bundled_pixel_s_body_is_its_5050_chip():
    """Length, Width, Height in metres, as its model gives them: drawn, not exported."""
    assert mvr.read_gdtf(mvr.DEFAULT_GDTF).body == pytest.approx((0.005, 0.005, 0.0012))


def test_a_gdtf_with_no_model_is_drawn_as_the_default_chip(tmp_path):
    assert mvr.read_gdtf(a_gdtf(tmp_path / "bare.gdtf")).body == mvr.DEFAULT_BODY


def test_a_mode_can_be_chosen_by_name(tmp_path):
    gdtf = a_gdtf(tmp_path / "two.gdtf", modes=("First", "Second"))

    assert mvr.read_gdtf(gdtf).mode == "First"
    assert mvr.read_gdtf(gdtf, "Second").mode == "Second"


def test_a_mode_it_does_not_have_says_which_it_has(tmp_path):
    gdtf = a_gdtf(tmp_path / "two.gdtf", modes=("First", "Second"))

    with pytest.raises(mvr.BadGdtf, match="'First', 'Second'"):
        mvr.read_gdtf(gdtf, "Third")


def test_a_16_bit_channel_takes_two(tmp_path):
    """Offset "4,5": coarse and fine, one after the other."""
    gdtf = a_gdtf(tmp_path / "rgbw16.gdtf", offsets=("1", "2", "3", "4,5", "None"))

    assert mvr.read_gdtf(gdtf).footprint == 5


@pytest.mark.parametrize(
    "contents, said",
    [
        (b"not a zip", "is not a GDTF file"),
        (None, "has no description.xml"),
    ],
)
def test_a_file_that_is_not_a_gdtf_is_refused(tmp_path, contents, said):
    where = tmp_path / "wrong.gdtf"
    if contents is None:
        with zipfile.ZipFile(where, "w") as archive:
            archive.writestr("readme.txt", "hello")
    else:
        where.write_bytes(contents)

    with pytest.raises(mvr.BadGdtf, match=said):
        mvr.read_gdtf(where)


def test_a_mode_over_two_dmx_breaks_is_refused(tmp_path):
    """Each pixel gets one address: a second break would need another."""
    gdtf = a_gdtf(tmp_path / "split.gdtf", offsets=("1", "1"), breaks=["1", "2"])

    with pytest.raises(mvr.BadGdtf, match="more than one DMX break"):
        mvr.read_gdtf(gdtf)


def test_a_mode_with_no_channels_is_refused(tmp_path):
    gdtf = a_gdtf(tmp_path / "empty.gdtf", offsets=())

    with pytest.raises(mvr.BadGdtf, match="takes 0 channels"):
        mvr.read_gdtf(gdtf)


# --------------------------------------------------------------- addresses


@pytest.mark.parametrize(
    "led_id, address",
    [
        (0, 1),  # universe 1, address 1
        (1, 4),
        (169, 508),  # the last whole pixel in universe 1: 508-510
        (170, 513),  # universe 2, address 1, rather than split over 511-513
        (340, 1025),  # universe 3, address 1
    ],
)
def test_rgb_pixels_fill_each_universe_with_whole_pixels(led_id, address):
    assert mvr.dmx_address(led_id, mvr.read_gdtf(mvr.DEFAULT_GDTF)) == address


def test_a_wider_pixel_fits_fewer_to_a_universe(tmp_path):
    rgbw = mvr.read_gdtf(a_gdtf(tmp_path / "rgbw.gdtf", offsets=("1", "2", "3", "4")))

    assert rgbw.per_universe == 128
    assert mvr.dmx_address(127, rgbw) == 509
    assert mvr.dmx_address(128, rgbw) == 513


def test_leds_are_patched_by_id_so_a_gap_keeps_its_channels():
    leds = a_map((0, (0, 0, 0), (0, 0, 1)), (5, (1, 0, 0), (0, 0, 1)))

    _, scene = opened(mvr.mvr_file(leds, "proj"))

    assert [f.find("./Addresses/Address").text for f in fixtures(scene)] == ["1", "16"]


# ------------------------------------------------------------ where it goes


def test_positions_are_turned_z_up_and_given_in_mm():
    """marimapper is y-up with +z towards the camera; MVR is z-up with +y away."""
    leds = a_map((0, (1.0, 2.0, 3.0), (0, 0, 1)))

    _, scene = opened(mvr.mvr_file(leds, "proj"))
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

    _, scene = opened(mvr.mvr_file(leds, "proj"))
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

    _, scene = opened(mvr.mvr_file(leds, "proj"))
    rotation, _ = matrix_of(fixtures(scene)[0])

    assert rotation[:, 0] == pytest.approx(x_axis, abs=1e-6)
    assert np.linalg.det(rotation) == pytest.approx(1.0, abs=1e-6)


def test_a_pixel_facing_down_hangs_as_gdtf_draws_it():
    """Facing the floor and lying along the map's x: MVR's own axes."""
    leds = a_map((0, (0, 0, 0), (0, -1, 0)))

    _, scene = opened(mvr.mvr_file(leds, "proj"))
    rotation, _ = matrix_of(fixtures(scene)[0])

    assert rotation == pytest.approx(np.eye(3), abs=1e-6)


def test_an_led_with_no_normal_faces_the_first_camera():
    leds = a_map((0, (0, 0, 0), (0, 0, 0)))

    _, scene = opened(mvr.mvr_file(leds, "proj"))
    rotation, _ = matrix_of(fixtures(scene)[0])

    assert -rotation[:, 2] == pytest.approx([0.0, -1.0, 0.0])


# ---------------------------------------------------------------- the file


def test_the_scene_names_the_gdtf_that_is_in_the_zip_beside_it():
    files, scene = opened(mvr.mvr_file(a_map((0, (0, 0, 0), (0, 0, 1))), "proj"))
    fixture = fixtures(scene)[0]

    spec = fixture.find("GDTFSpec").text
    assert spec == mvr.DEFAULT_GDTF.name
    assert files[spec] == mvr.DEFAULT_GDTF.read_bytes()
    assert fixture.find("GDTFMode").text == "Standard mode"


def test_the_scene_says_what_made_it():
    _, scene = opened(mvr.mvr_file(a_map((0, (0, 0, 0), (0, 0, 1))), "proj"))

    assert scene.tag == "GeneralSceneDescription"
    assert (scene.get("verMajor"), scene.get("verMinor")) == ("1", "6")
    assert scene.get("provider") == "MariMapper"
    assert scene.get("providerVersion")


def test_each_led_is_a_fixture_named_and_numbered_by_its_id():
    leds = a_map((3, (0, 0, 0), (0, 0, 1)), (7, (1, 0, 0), (0, 0, 1)))

    _, scene = opened(mvr.mvr_file(leds, "proj"))

    assert [f.get("name") for f in fixtures(scene)] == ["Pixel 3", "Pixel 7"]
    assert [f.find("FixtureID").text for f in fixtures(scene)] == ["3", "7"]
    assert scene.find("./Scene/Layers/Layer").get("name") == "proj"


def test_exporting_again_gives_the_same_fixtures():
    """So a desk re-importing the scene updates the fixtures it has."""
    leds = a_map((0, (0, 0, 0), (0, 0, 1)), (1, (1, 0, 0), (0, 0, 1)))

    first = [f.get("uuid") for f in fixtures(opened(mvr.mvr_file(leds, "proj"))[1])]
    again = [f.get("uuid") for f in fixtures(opened(mvr.mvr_file(leds, "proj"))[1])]
    other = [f.get("uuid") for f in fixtures(opened(mvr.mvr_file(leds, "other"))[1])]

    assert first == again
    assert len(set(first)) == 2
    assert not set(first) & set(other)


def test_a_chosen_gdtf_replaces_the_bundled_pixel(tmp_path):
    gdtf = a_gdtf(tmp_path / "Me@RGBW@v1.gdtf", offsets=("1", "2", "3", "4"))
    mvr.use_fixture_type(mvr.read_gdtf(gdtf))

    files, scene = opened(mvr.mvr_file(a_map((1, (0, 0, 0), (0, 0, 1))), "proj"))

    assert fixtures(scene)[0].find("GDTFSpec").text == "Me@RGBW@v1.gdtf"
    assert fixtures(scene)[0].find("./Addresses/Address").text == "5"
    assert "Me@RGBW@v1.gdtf" in files
    assert mvr.DEFAULT_GDTF.name not in files


# ------------------------------------------------------- as a download


def test_the_download_is_named_as_an_mvr():
    state = MMState()
    state.name = "proj"

    download = exports.build(exports.MVR_KIND, state, a_map((0, (0, 0, 0), (0, 0, 1))))

    assert download.filename == "led_map.mvr"
    assert mvr.SCENE_FILE in opened(download.content)[0]


def test_an_mvr_of_a_map_never_reconstructed_says_so():
    with pytest.raises(exports.NothingToExport):
        exports.build(exports.MVR_KIND, MMState(), LedMap.empty())


# ------------------------------------------------------------------ the CLI


def test_a_gdtf_is_read_at_startup(tmp_path):
    from marimapper.ui.app import parse_args

    gdtf = a_gdtf(tmp_path / "rgbw.gdtf", offsets=("1", "2", "3", "4"))

    args = parse_args(["--gdtf", str(gdtf)])

    assert args.fixture_type.path == gdtf
    assert args.fixture_type.footprint == 4


def test_without_a_gdtf_the_bundled_pixel_is_kept():
    from marimapper.ui.app import parse_args

    assert parse_args([]).fixture_type is None


def test_a_mode_alone_picks_one_of_the_bundled_pixel_s():
    from marimapper.ui.app import parse_args

    args = parse_args(["--gdtf-mode", "Standard mode"])

    assert args.fixture_type.path == mvr.DEFAULT_GDTF


@pytest.mark.parametrize(
    "argv, said",
    [
        (["--gdtf", "{tmp}/missing.gdtf"], "there is no file at"),
        (["--gdtf", "{tmp}/bad.gdtf"], "is not a GDTF file"),
        (["--gdtf-mode", "Nope"], "no DMX mode called 'Nope'"),
    ],
)
def test_a_gdtf_that_won_t_do_stops_it_at_once(tmp_path, capsys, argv, said):
    from marimapper.ui.app import parse_args

    (tmp_path / "bad.gdtf").write_text("not a zip")
    argv = [arg.format(tmp=tmp_path) for arg in argv]

    with pytest.raises(SystemExit) as stopped:
        parse_args(argv)

    assert stopped.value.code == 2
    assert said in capsys.readouterr().err
