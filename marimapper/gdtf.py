"""A GDTF file: the modes a fixture can be patched in, and what it looks like.

GDTF (DIN SPEC 15800) is a zip holding description.xml and the fixture's 3D
models. A fixture is a tree of geometries, each placed against its parent and
drawn as a model. It is z-up, in metres, hanging: its beam shines down its -z.
"""

import logging
import re
import struct
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import numpy as np
import trimesh

logger = logging.getLogger(__name__)

SUFFIX = ".gdtf"

# a plain RGB pixel, offered beside whatever is in the fixtures folder
BUNDLED = (
    Path(__file__).parent
    / "fixtures"
    / "Advatek@8-bit_RGB_SMD_5050_Pixel@Pre-Release.gdtf"
)

UNIVERSE_SIZE = 512

# Length, Width, Height of a fixture whose GDTF says nothing of how it looks,
# in metres: the bundled pixel's SMD 5050 chip
DEFAULT_BODY = (0.005, 0.005, 0.0012)

# where a model's file may be, the one to draw first: the default detail, then
# the low, then the high. glTF is the format the spec prefers
MODEL_FILES = tuple(
    (f"models/{kind}{detail}/", suffix)
    for detail in ("", "_low", "_high")
    for kind, suffix in (("gltf", ".glb"), ("3ds", ".3ds"))
)

# parts of the tree that aren't there to be seen
NOT_DRAWN = {"WiringObject", "Inventory", "Magnet", "Break", "PinPatch"}
REFERENCE = "GeometryReference"
# a reference to a geometry that holds it would never end
DEEPEST = 20


class BadGdtf(ValueError):
    """A file that can't be used as a fixture."""


@dataclass(frozen=True)
class FixtureType:
    """A GDTF file in one of its DMX modes: what an LED is patched as."""

    path: Path
    mode: str
    footprint: int  # channels it takes
    geometry: str = ""  # the top of the mode's geometry tree
    version: tuple = ()  # of the file: a changed one is another fixture type

    @property
    def filename(self) -> str:
        return self.path.name


@dataclass(frozen=True, eq=False)
class Shape:
    """What a fixture looks like: one mesh, in metres on its own axes."""

    vertices: np.ndarray  # (n, 3)
    faces: np.ndarray  # (m, 3), rows of vertices


def version_of(path: Path) -> tuple:
    """Changes when the file does."""
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size


def read(path) -> dict[str, FixtureType]:
    """Each mode an LED can be patched in, by name, in the file's order.

    Raises BadGdtf saying what's wrong when there are none."""
    path = Path(path)
    description = describe(path)
    try:
        version = version_of(path)
    except OSError as why:  # gone since it was opened
        raise BadGdtf(f"{path.name} won't read: {why}") from why
    found = description.findall("./FixtureType/DMXModes/DMXMode")
    if not found:
        raise BadGdtf(f"{path.name} has no DMX modes")

    modes, refused = {}, None
    for mode in found:
        name = mode.get("Name", "")
        try:
            footprint = footprint_of(mode, description, path.name)
        except BadGdtf as why:
            refused = refused or why
            continue
        modes[name] = FixtureType(
            path, name, footprint, mode.get("Geometry", ""), version
        )
    if not modes:
        raise refused
    return modes


def describe(path: Path) -> ET.Element:
    """The file's description.xml."""
    name = path.name
    try:
        with zipfile.ZipFile(path) as archive:
            return ET.fromstring(archive.read("description.xml"))
    except (OSError, zipfile.BadZipFile) as why:
        raise BadGdtf(f"{name} is not a GDTF file: {why}") from why
    except KeyError:
        raise BadGdtf(f"{name} is not a GDTF file: it has no description.xml") from None
    except ET.ParseError as why:
        raise BadGdtf(f"{name} has a description.xml that won't read: {why}") from why
    except Exception as why:
        # a password, damaged data, a compression or encoding Python hasn't
        # got: each raises its own kind, and any of them let through here
        # would stop Marimapper starting
        raise BadGdtf(f"{name} won't read: {why}") from why


# ------------------------------------------------------- the geometry tree


def top_geometries(description: ET.Element) -> dict:
    """The trees a mode can start at, and a reference can stand for, by name."""
    return {
        geometry.get("Name"): geometry
        for geometry in description.findall("./FixtureType/Geometries/*")
    }


def copies_of_each(tree: ET.Element, tops: dict, breaks=None, depth: int = 0):
    """(the names in it, its breaks) for the tree itself, then for each copy a
    GeometryReference makes of another. breaks: [(DMX break, offset)] where
    that copy's channels go; None for the tree itself."""
    names, references = set(), []
    for part in tree.iter():
        if part.get("Name"):
            names.add(part.get("Name"))
        if part.tag == REFERENCE:
            references.append(part)
    yield names, breaks

    for reference in references if depth < DEEPEST else ():
        target = tops.get(reference.get("Geometry"))
        if target is not None:
            placed = [
                (int(b.get("DMXBreak", "1")), address_of(b.get("DMXOffset", "1")))
                for b in reference.findall("Break")
            ]
            yield from copies_of_each(target, tops, placed, depth + 1)


def address_of(text: str) -> int:
    """An address, absolute or as Universe.Address."""
    universe, dot, address = text.partition(".")
    if not dot:
        return int(text)
    return (int(universe) - 1) * UNIVERSE_SIZE + int(address)


def footprint_of(mode: ET.Element, description: ET.Element, filename: str) -> int:
    """How many channels the mode takes: its highest offset. A 16-bit channel
    has two, "1,2"; a virtual one has none. A bar of pixels gives one pixel's
    channels, and where each copy of that pixel starts."""
    said = f"{filename} mode {mode.get('Name')!r}"
    tops = top_geometries(description)
    tree = tops.get(mode.get("Geometry"))
    highest = 0
    try:
        copies = list(copies_of_each(tree, tops)) if tree is not None else []
        for channel in mode.findall("./DMXChannels/DMXChannel"):
            text = channel.get("Offset") or "None"
            if text == "None":
                continue
            offset = max(int(part) for part in text.split(","))
            wanted = channel.get("DMXBreak", "1")
            its_copies = [b for names, b in copies if channel.get("Geometry") in names]
            for breaks in its_copies or [None]:
                dmx_break, start = break_and_start(wanted, breaks)
                if dmx_break != 1:
                    raise BadGdtf(
                        f"{said} needs more than one DMX address, and each LED "
                        "is patched at one"
                    )
                highest = max(highest, start + offset - 1)
    except (ValueError, TypeError) as why:
        if isinstance(why, BadGdtf):
            raise
        raise BadGdtf(f"{said} has a channel that won't read: {why}") from None

    if not 0 < highest <= UNIVERSE_SIZE:
        raise BadGdtf(
            f"{said} takes {highest} channels; it needs between 1 and {UNIVERSE_SIZE}"
        )
    return highest


def break_and_start(wanted: str, breaks) -> tuple:
    """(DMX break, first address) of a channel in a copy with these breaks. One
    marked Overwrite goes where the copy's last break says."""
    if not breaks:
        return (1 if wanted == "Overwrite" else int(wanted)), 1
    if wanted == "Overwrite":
        return breaks[-1]
    return int(wanted), dict(breaks).get(int(wanted), 1)


# --------------------------------------------------------- what it looks like


@lru_cache(maxsize=64)
def shape_of(fixture: FixtureType) -> Shape:
    """The fixture's models, each where its geometry puts it, as one mesh. A
    model that won't read is drawn as the box it fills, and a fixture with
    none at all as the bundled pixel's chip."""
    meshes = []
    try:
        description = describe(fixture.path)
        tops = top_geometries(description)
        with zipfile.ZipFile(fixture.path) as archive:
            models = Models(description, archive)
            tree = tops.get(fixture.geometry)
            if tree is not None:
                meshes = list(drawn(tree, tops, models, np.eye(4)))
    except (BadGdtf, OSError, zipfile.BadZipFile, ValueError) as why:
        logger.warning("Can't draw %s: %s", fixture.filename, why)

    if not meshes:
        meshes = [trimesh.creation.box(extents=DEFAULT_BODY)]
    whole = trimesh.util.concatenate(meshes)
    return Shape(np.asarray(whole.vertices), np.asarray(whole.faces))


def drawn(part: ET.Element, tops: dict, models, parent, model: str = None, depth=0):
    """A mesh for each model in this part of the tree, in the fixture's axes.
    model: drawn in place of the part's own, as a reference may ask."""
    if part.tag in NOT_DRAWN or depth > DEEPEST:
        return
    placed = parent @ matrix_from(part.get("Position"))

    if part.tag == REFERENCE:
        target = tops.get(part.get("Geometry"))
        if target is not None:
            # it goes where the reference says, not where the geometry is
            yield from drawn_here(
                target, tops, models, placed, part.get("Model"), depth + 1
            )
        return
    yield from drawn_here(part, tops, models, placed, model, depth)


def drawn_here(part, tops, models, placed, model, depth):
    mesh = models.mesh(model or part.get("Model"))
    if mesh is not None:
        yield mesh.copy().apply_transform(placed)
    for child in part:
        yield from drawn(child, tops, models, placed, depth=depth + 1)


def matrix_from(text) -> np.ndarray:
    """{r,r,r,x}{r,r,r,y}{r,r,r,z}{0,0,0,1}; no text is no move."""
    if not text:
        return np.eye(4)
    numbers = [float(n) for n in re.split(r"[{},\s]+", text) if n]
    if len(numbers) != 16:
        raise ValueError(f"a position of {len(numbers)} numbers, not 16")
    return np.array(numbers).reshape(4, 4)


class Models:
    """The file's models, each read once."""

    def __init__(self, description: ET.Element, archive: zipfile.ZipFile):
        self._archive = archive
        # looked up without regard to case, as Windows tools write them
        self._files = {name.lower(): name for name in archive.namelist()}
        self._models = {
            model.get("Name"): model
            for model in description.findall("./FixtureType/Models/Model")
        }
        self._meshes = {}

    def mesh(self, name):
        """The model's mesh, at the size the GDTF gives it. None: no such model."""
        if name not in self._meshes:
            model = self._models.get(name)
            self._meshes[name] = None if model is None else self._made(model)
        return self._meshes[name]

    def _made(self, model: ET.Element):
        size = np.array(
            [number(model.get(axis)) for axis in ("Length", "Width", "Height")]
        )
        mesh = self._from_file(model.get("File"))
        if mesh is None:
            return primitive(model.get("PrimitiveType"), size)

        # drawn at the size given, whatever the file is in; grown from its
        # own origin, which is where the geometry places it
        extents = np.ptp(mesh.vertices, axis=0)
        scale = np.ones(3)
        known = (size > 0) & (extents > 0)
        scale[known] = size[known] / extents[known]
        mesh.vertices = mesh.vertices * scale
        return mesh

    def _from_file(self, name):
        if not name:
            return None
        for folder, suffix in MODEL_FILES:
            member = self._files.get(f"{folder}{name}{suffix}".lower())
            if member is None:
                continue
            read_mesh = read_glb if suffix == ".glb" else read_3ds
            try:
                mesh = read_mesh(self._archive.read(member))
            except Exception as why:  # whatever a broken model makes trimesh raise
                logger.warning("Can't read the model %s: %s", member, why)
                continue
            if len(mesh.faces):
                return mesh
        return None


def number(text) -> float:
    try:
        return float(text)
    except (TypeError, ValueError):
        return 0.0


def primitive(kind, size: np.ndarray):
    """A model with no file: the shape named, or the box it fills."""
    if not np.all(size > 0):
        return None
    if kind == "Cylinder":
        mesh = trimesh.creation.cylinder(radius=0.5, height=1.0, sections=16)
    elif kind == "Sphere":
        mesh = trimesh.creation.icosphere(subdivisions=1, radius=0.5)
    else:
        mesh = trimesh.creation.box(extents=(1.0, 1.0, 1.0))
    mesh.vertices = mesh.vertices * size
    return mesh


def read_glb(content: bytes) -> trimesh.Trimesh:
    """A glTF binary, turned from its y-up to GDTF's z-up."""
    mesh = trimesh.load(BytesIO(content), file_type="glb", force="mesh")
    x, y, z = np.asarray(mesh.vertices, dtype=float).T
    return trimesh.Trimesh(
        np.column_stack([x, -z, y]), np.asarray(mesh.faces), process=False
    )


# the 3DS chunks that hold triangles, and the ones to look inside for them
MAIN, EDITOR, OBJECT, TRIANGLES = 0x4D4D, 0x3D3D, 0x4000, 0x4100
VERTICES, FACES = 0x4110, 0x4120
MM = 0.001


def read_3ds(content: bytes) -> trimesh.Trimesh:
    """Every object's triangles in a 3DS file, taken to be in mm. It is a tree
    of chunks, each a 2 byte kind, a 4 byte length and what it holds."""
    vertices, faces, offset = [], [], 0

    def chunks(start, end):
        while start + 6 <= end:
            kind, length = struct.unpack_from("<HI", content, start)
            if length < 6 or start + length > end:
                raise ValueError("a 3DS chunk runs past its end")
            yield kind, start + 6, start + length
            start += length

    def look_in(start, end):
        nonlocal offset
        for kind, inside, finish in chunks(start, end):
            if kind == OBJECT:  # its name first, ended by a zero
                inside = content.index(b"\0", inside, finish) + 1
            if kind in (MAIN, EDITOR, OBJECT):
                look_in(inside, finish)
            elif kind == TRIANGLES:
                first, count = offset, 0
                for part, at, _ in chunks(inside, finish):
                    if part not in (VERTICES, FACES):
                        continue
                    (many,) = struct.unpack_from("<H", content, at)
                    if part == VERTICES:
                        vertices.append(
                            np.frombuffer(content, "<f4", many * 3, at + 2)
                            .reshape(-1, 3)
                            .astype(float)
                        )
                        count = many
                    else:  # three corners, and flags
                        corners = np.frombuffer(content, "<u2", many * 4, at + 2)
                        faces.append(
                            corners.reshape(-1, 4)[:, :3].astype(np.int64) + first
                        )
                offset += count

    look_in(0, len(content))
    if not vertices or not faces:
        raise ValueError("a 3DS file with no triangles")
    vertices, faces = np.concatenate(vertices), np.concatenate(faces)
    if faces.max() >= len(vertices):
        raise ValueError("a 3DS face with a corner that isn't there")
    return trimesh.Trimesh(vertices * MM, faces, process=False)
