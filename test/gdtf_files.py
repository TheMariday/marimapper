"""GDTF files for the tests, made as small as each test can do with."""

import struct
import zipfile

import numpy as np
import trimesh


def channels(count, geometry="Body", dmx_break="1") -> str:
    """That many 8-bit channels, one after the other."""
    return "".join(
        f'<DMXChannel DMXBreak="{dmx_break}" Offset="{offset}" Geometry="{geometry}"/>'
        for offset in range(1, count + 1)
    )


def mode(name="Standard", inside=None, geometry="Body") -> str:
    inside = channels(4) if inside is None else inside
    return (
        f'<DMXMode Name="{name}" Geometry="{geometry}">'
        f"<DMXChannels>{inside}</DMXChannels></DMXMode>"
    )


def a_gdtf(path, modes=None, geometries=None, models="", files=None):
    """Write one: by default one mode of 4 channels, and a body with no model."""
    modes = mode() if modes is None else modes
    geometries = '<Geometry Name="Body"/>' if geometries is None else geometries
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "description.xml",
            f'<GDTF DataVersion="1.2"><FixtureType Name="Test"><Models>{models}'
            f"</Models><Geometries>{geometries}</Geometries><DMXModes>{modes}"
            "</DMXModes></FixtureType></GDTF>",
        )
        for name, content in (files or {}).items():
            archive.writestr(name, content)
    return path


def as_glb(mesh: trimesh.Trimesh) -> bytes:
    """A z-up mesh as glTF has it, y-up."""
    x, y, z = mesh.vertices.T
    turned = trimesh.Trimesh(np.column_stack([x, z, -y]), mesh.faces, process=False)
    return turned.export(file_type="glb")


def as_3ds(*meshes) -> bytes:
    """Meshes in metres as the objects of a 3DS file, which is in mm."""

    def chunk(kind, content):
        return struct.pack("<HI", kind, 6 + len(content)) + content

    objects = b""
    for mesh in meshes:
        vertices = (mesh.vertices * 1000).astype("<f4").tobytes()
        # each face carries flags after its corners
        faces = np.column_stack([mesh.faces, np.full(len(mesh.faces), 7)])
        triangles = chunk(
            0x4110, struct.pack("<H", len(mesh.vertices)) + vertices
        ) + chunk(0x4120, struct.pack("<H", len(faces)) + faces.astype("<u2").tobytes())
        objects += chunk(0x4000, b"object\0" + chunk(0x4100, triangles))
    version = chunk(0x0002, struct.pack("<I", 3))
    return chunk(0x4D4D, version + chunk(0x3D3D, objects))
