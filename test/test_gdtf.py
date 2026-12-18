"""Reading a GDTF: the modes it can be patched in, how many channels each
takes, and what it looks like, true to size and the right way up."""

import zipfile

import numpy as np
import pytest
import trimesh
from gdtf_files import a_gdtf, as_3ds, as_glb, channels, mode

from marimapper import gdtf

AT = "{{1,0,0,{x}}}{{0,1,0,{y}}}{{0,0,1,{z}}}{{0,0,0,1}}"


def shape(path, **written) -> gdtf.Shape:
    """What its first mode looks like."""
    return gdtf.shape_of(next(iter(gdtf.read(a_gdtf(path, **written)).values())))


def sides(found: gdtf.Shape) -> np.ndarray:
    return np.ptp(found.vertices, axis=0)


# ----------------------------------------------------------------- its modes


def test_the_bundled_fixture_is_an_rgb_pixel():
    (pixel,) = gdtf.read(gdtf.BUNDLED).values()

    assert pixel.footprint == 3
    assert pixel.filename == gdtf.BUNDLED.name


def test_every_mode_is_read_with_its_channels(tmp_path):
    path = a_gdtf(
        tmp_path / "par.gdtf",
        modes=mode("4 channel", channels(4)) + mode("8 channel", channels(8)),
    )

    found = gdtf.read(path)

    assert {name: f.footprint for name, f in found.items()} == {
        "4 channel": 4,
        "8 channel": 8,
    }


def test_a_16_bit_channel_takes_two_and_a_virtual_one_none(tmp_path):
    inside = (
        '<DMXChannel DMXBreak="1" Offset="1,2" Geometry="Body"/>'
        '<DMXChannel DMXBreak="1" Offset="None" Geometry="Body"/>'
        '<DMXChannel DMXBreak="1" Offset="" Geometry="Body"/>'
    )
    path = a_gdtf(tmp_path / "dimmer.gdtf", modes=mode(inside=inside))

    assert gdtf.read(path)["Standard"].footprint == 2


def references(count, apart=3) -> str:
    return "".join(
        f'<GeometryReference Name="Pixel {i}" Geometry="Pixel" Model="{{model}}" '
        f'Position="{AT.format(x=i / 10, y=0, z=0)}">'
        f'<Break DMXBreak="1" DMXOffset="{1 + apart * i}"/></GeometryReference>'
        for i in range(count)
    ).replace(' Model="{model}"', "")


@pytest.mark.parametrize("dmx_break", ["Overwrite", "1"])
def test_a_bar_of_pixels_takes_every_pixel_s_channels(tmp_path, dmx_break):
    """It lists one pixel's channels, and where each copy of it starts."""
    path = a_gdtf(
        tmp_path / "bar.gdtf",
        modes=mode(inside=channels(3, "Pixel", dmx_break)),
        geometries=f'<Geometry Name="Body">{references(10)}</Geometry>'
        '<Geometry Name="Pixel"/>',
    )

    assert gdtf.read(path)["Standard"].footprint == 30


def test_a_geometry_that_refers_to_itself_still_ends(tmp_path):
    path = a_gdtf(
        tmp_path / "loop.gdtf",
        geometries='<Geometry Name="Body" Model="Box">'
        '<GeometryReference Name="Again" Geometry="Body"/></Geometry>',
        models='<Model Name="Box" Length="1" Width="1" Height="1"/>',
    )

    (fixture,) = gdtf.read(path).values()

    assert fixture.footprint == 4
    assert len(gdtf.shape_of(fixture).faces)


def test_a_mode_that_won_t_do_is_left_out_and_the_rest_offered(tmp_path):
    path = a_gdtf(
        tmp_path / "two.gdtf",
        modes=mode("Split", channels(2, dmx_break="2")) + mode("Whole"),
    )

    assert list(gdtf.read(path)) == ["Whole"]


@pytest.mark.parametrize(
    "modes, why",
    [
        ("", "has no DMX modes"),
        (mode(inside=channels(2, dmx_break="2")), "more than one DMX address"),
        (mode(inside=""), "takes 0 channels"),
        (mode(inside=channels(513)), "takes 513 channels"),
        (mode(inside='<DMXChannel Offset="one"/>'), "won't read"),
    ],
)
def test_a_gdtf_no_led_can_be_patched_as_says_why(tmp_path, modes, why):
    path = a_gdtf(tmp_path / "bad.gdtf", modes=modes)

    with pytest.raises(gdtf.BadGdtf, match=why) as refused:
        gdtf.read(path)
    assert "bad.gdtf" in str(refused.value)


def test_a_file_that_isn_t_a_gdtf_says_so(tmp_path):
    path = tmp_path / "notes.gdtf"
    path.write_text("not a zip")
    with pytest.raises(gdtf.BadGdtf, match="notes.gdtf is not a GDTF file"):
        gdtf.read(path)

    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("readme.txt", "")
    with pytest.raises(gdtf.BadGdtf, match="no description.xml"):
        gdtf.read(path)

    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("description.xml", "<GDTF>")
    with pytest.raises(gdtf.BadGdtf, match="won't read"):
        gdtf.read(path)


def tampered(path, at, was_at, value):
    """Set the same field in the zip's two headers for its first file."""
    content = bytearray(path.read_bytes())
    content[at] = content[content.index(b"PK\1\2") + was_at] = value
    path.write_bytes(content)


def locked(path):
    tampered(a_gdtf(path), 6, 8, 1)


def oddly_compressed(path):
    tampered(a_gdtf(path), 8, 10, 99)


def damaged(path):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("description.xml", "<GDTF>" + "words " * 500 + "</GDTF>")
    content = bytearray(path.read_bytes())
    content[50:58] = b"\xff" * 8
    path.write_bytes(content)


def oddly_encoded(path):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("description.xml", '<?xml version="1.0" encoding="x-9"?><G/>')


@pytest.mark.parametrize("spoil", [locked, oddly_compressed, damaged, oddly_encoded])
def test_a_zip_that_won_t_open_says_so(tmp_path, spoil):
    """Each raises something different, and the folder is read as Marimapper
    starts: one let through stopped it starting."""
    path = tmp_path / "bad.gdtf"
    spoil(path)

    with pytest.raises(gdtf.BadGdtf, match="bad.gdtf"):
        gdtf.read(path)


# -------------------------------------------------------- what it looks like


def uneven() -> trimesh.Trimesh:
    """Nothing about it the same on two axes, so no turn goes unseen: it runs
    x 0 to 0.3, y 0 to 0.2, z 0 to 0.1."""
    box = trimesh.creation.box(extents=(0.3, 0.2, 0.1))
    box.apply_translation((0.15, 0.1, 0.05))
    return box


SIZE = 'Length="0.3" Width="0.2" Height="0.1"'
BODY = '<Geometry Name="Body" Model="Box"/>'


@pytest.mark.parametrize(
    "member, written",
    [
        ("models/gltf/box.glb", as_glb),
        ("models/3ds/box.3ds", as_3ds),
        ("models/gltf_low/box.glb", as_glb),
        ("Models/3DS/BOX.3DS", as_3ds),
    ],
)
def test_a_model_is_read_the_right_way_up(tmp_path, member, written):
    """glTF is y-up and 3DS in mm; GDTF is z-up and in metres."""
    found = shape(
        tmp_path / "box.gdtf",
        geometries=BODY,
        models=f'<Model Name="Box" File="box" {SIZE}/>',
        files={member: written(uneven())},
    )

    assert found.vertices.min(axis=0) == pytest.approx([0, 0, 0], abs=1e-6)
    assert found.vertices.max(axis=0) == pytest.approx([0.3, 0.2, 0.1], abs=1e-6)


def test_every_object_in_a_3ds_is_drawn(tmp_path):
    one = trimesh.creation.box(extents=(0.1, 0.1, 0.1))
    other = one.copy().apply_translation((0.4, 0, 0))

    found = shape(
        tmp_path / "pair.gdtf",
        geometries=BODY,
        models='<Model Name="Box" File="pair"/>',
        files={"models/3ds/pair.3ds": as_3ds(one, other)},
    )

    assert len(found.faces) == 24
    assert sides(found) == pytest.approx([0.5, 0.1, 0.1], abs=1e-6)


def test_the_gdtf_s_size_beats_the_model_s_own(tmp_path):
    """Files come in whatever unit their maker drew in."""
    found = shape(
        tmp_path / "box.gdtf",
        geometries=BODY,
        models='<Model Name="Box" File="box" Length="3" Width="4" Height="5"/>',
        files={"models/gltf/box.glb": as_glb(uneven())},
    )

    assert sides(found) == pytest.approx([3, 4, 5])


def test_parts_are_placed_against_the_one_they_are_in(tmp_path):
    """Up a metre, then along a metre from there. The last number of each row
    is the move, unlike MVR's."""
    inner = f'<Beam Name="Lens" Model="Box" Position="{AT.format(x=1, y=0, z=0)}"/>'
    found = shape(
        tmp_path / "arm.gdtf",
        geometries=f'<Geometry Name="Body" Position="{AT.format(x=0, y=0, z=1)}">'
        f"{inner}</Geometry>",
        models=f'<Model Name="Box" {SIZE}/>',
    )

    middle = (found.vertices.min(axis=0) + found.vertices.max(axis=0)) / 2
    assert middle == pytest.approx([1, 0, 1])


def test_each_copy_of_a_pixel_is_drawn_where_its_reference_is(tmp_path):
    found = shape(
        tmp_path / "bar.gdtf",
        geometries=f'<Geometry Name="Body">{references(3)}</Geometry>'
        # its own place is not used
        f'<Geometry Name="Pixel" Model="Dot" Position="{AT.format(x=9, y=9, z=9)}"/>',
        models='<Model Name="Dot" Length="0.01" Width="0.01" Height="0.01"/>',
        modes=mode(inside=channels(3, "Pixel", "Overwrite")),
    )

    assert len(found.faces) == 36
    assert found.vertices.max(axis=0) == pytest.approx([0.205, 0.005, 0.005])


@pytest.mark.parametrize("kind", ["Cube", "Cylinder", "Sphere", "Yoke"])
def test_a_model_with_no_file_is_a_shape_of_its_size(tmp_path, kind):
    found = shape(
        tmp_path / "plain.gdtf",
        geometries=BODY,
        models=f'<Model Name="Box" PrimitiveType="{kind}" {SIZE}/>',
    )

    assert sides(found) == pytest.approx([0.3, 0.2, 0.1], rel=0.05)


def test_a_model_that_won_t_read_is_the_box_it_fills(tmp_path):
    found = shape(
        tmp_path / "broken.gdtf",
        geometries=BODY,
        models=f'<Model Name="Box" File="box" {SIZE}/>',
        files={
            "models/gltf/box.glb": b"not a model",
            "models/3ds/box.3ds": as_3ds(uneven())[:-20],
        },
    )

    assert sides(found) == pytest.approx([0.3, 0.2, 0.1])


def test_a_fixture_with_nothing_to_show_is_drawn_as_a_chip(tmp_path):
    found = shape(tmp_path / "bare.gdtf")

    assert sides(found) == pytest.approx(gdtf.DEFAULT_BODY)
