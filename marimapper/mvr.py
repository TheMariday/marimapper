"""The map as an MVR scene: one fixture per LED, for lighting desks and visualisers.

MVR (DIN SPEC 15801) is a zip holding GeneralSceneDescription.xml and the GDTF
file of every fixture type it places. Its scene is right-handed and z-up, in
millimetres. A GDTF beam shines down its fixture's -z.
"""

import importlib.metadata
import io
import uuid
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from marimapper.led import LedMap, facing

# a plain RGB pixel, used unless --gdtf names another
DEFAULT_GDTF = (
    Path(__file__).parent / "gdtf" / "Advatek@8-bit_RGB_SMD_5050_Pixel@Pre-Release.gdtf"
)

# Length, Width, Height of a fixture whose GDTF gives its body no size, in
# metres: the bundled pixel's SMD 5050 chip
DEFAULT_BODY = (0.005, 0.005, 0.0012)

# the map has no size of its own: call each unit this many millimetres
MM_PER_UNIT = 25.0

UNIVERSE_SIZE = 512
# MVR counts universes from 1: LED 0 is patched at universe 1, address 1
FIRST_UNIVERSE = 1

MVR_VERSION = (1, 6)
SCENE_FILE = "GeneralSceneDescription.xml"

# uuids made from the project and LED, so exporting again gives the same fixtures
UUID_NAMESPACE = uuid.UUID("6f1b0a52-6b8e-4d0f-9a43-5c2a1d7e9b10")


class BadGdtf(ValueError):
    """A file that can't be used as the pixel's fixture type."""


@dataclass(frozen=True)
class FixtureType:
    """A GDTF file and the one DMX mode of it that every pixel is patched in."""

    path: Path
    mode: str
    footprint: int  # channels each pixel takes
    # the box its top geometry's model fills, in metres, along its x, y and z
    body: tuple = DEFAULT_BODY

    @property
    def filename(self) -> str:
        return self.path.name

    @property
    def per_universe(self) -> int:
        """Pixels are never split across two universes."""
        return UNIVERSE_SIZE // self.footprint


def read_gdtf(path, mode: str = None) -> FixtureType:
    """The fixture type in a GDTF file, in the mode named or else its first.

    Raises BadGdtf saying what's wrong, so it can be refused at startup."""
    path = Path(path)
    try:
        with zipfile.ZipFile(path) as archive:
            description = ET.fromstring(archive.read("description.xml"))
    except (OSError, zipfile.BadZipFile) as why:
        raise BadGdtf(f"{path} is not a GDTF file: {why}") from why
    except KeyError:
        raise BadGdtf(f"{path} is not a GDTF file: it has no description.xml") from None
    except ET.ParseError as why:
        raise BadGdtf(f"{path} has a description.xml that won't read: {why}") from why

    modes = description.findall("./FixtureType/DMXModes/DMXMode")
    names = [m.get("Name", "") for m in modes]
    if not modes:
        raise BadGdtf(f"{path} has no DMX modes")

    if mode is None:
        chosen = modes[0]
    elif mode in names:
        chosen = modes[names.index(mode)]
    else:
        raise BadGdtf(
            f"{path} has no DMX mode called {mode!r}. "
            f"It has: {', '.join(repr(n) for n in names)}"
        )

    return FixtureType(
        path,
        chosen.get("Name", ""),
        footprint_of(chosen, path),
        body_of(description, chosen.get("Geometry")),
    )


def body_of(description: ET.Element, geometry: str) -> tuple:
    """Length, Width and Height of the model the mode's top geometry draws.
    Only drawn, never exported: a GDTF without one still does."""
    fixture = description.find("./FixtureType")
    top = next(
        (g for g in fixture.findall("./Geometries/*") if g.get("Name") == geometry),
        None,
    )
    model = next(
        (
            m
            for m in fixture.findall("./Models/Model")
            if top is not None and m.get("Name") == top.get("Model")
        ),
        None,
    )
    try:
        size = tuple(float(model.get(axis)) for axis in ("Length", "Width", "Height"))
    except (AttributeError, TypeError, ValueError):
        return DEFAULT_BODY
    return size if all(axis > 0 for axis in size) else DEFAULT_BODY


def footprint_of(mode: ET.Element, path: Path) -> int:
    """How many channels the mode takes: its highest offset. A 16-bit channel
    has two, "1,2"; a virtual one has none."""
    offsets = []
    for channel in mode.findall("./DMXChannels/DMXChannel"):
        dmx_break = channel.get("DMXBreak", "1")
        if dmx_break not in ("1", "Overwrite"):
            raise BadGdtf(
                f"{path} mode {mode.get('Name')!r} spans more than one DMX break; "
                "each pixel is patched at one address"
            )
        text = channel.get("Offset", "None")
        if text and text != "None":
            try:
                offsets.extend(int(offset) for offset in text.split(","))
            except ValueError:
                raise BadGdtf(f"{path} has a channel at offset {text!r}") from None

    footprint = max(offsets, default=0)
    if not 0 < footprint <= UNIVERSE_SIZE:
        raise BadGdtf(
            f"{path} mode {mode.get('Name')!r} takes {footprint} channels; "
            f"a pixel needs between 1 and {UNIVERSE_SIZE}"
        )
    return footprint


_chosen: FixtureType | None = None


def use_fixture_type(fixture_type: FixtureType | None) -> None:
    """Patch every pixel as this from now on, in place of the default; None
    goes back to the default."""
    global _chosen
    _chosen = fixture_type


def fixture_type() -> FixtureType:
    """The one chosen, or the bundled pixel. Read when first asked for."""
    global _chosen
    if _chosen is None:
        _chosen = read_gdtf(DEFAULT_GDTF)
    return _chosen


# ------------------------------------------------------------- where it goes


def mvr_axes(vectors: np.ndarray) -> np.ndarray:
    """marimapper's y-up, +z towards the first camera, to MVR's z-up, +y away
    from the viewer: [x, -z, y], a quarter turn about x."""
    vectors = np.asarray(vectors, dtype=float)
    return np.stack([vectors[..., 0], -vectors[..., 2], vectors[..., 1]], axis=-1)


# a fixture's x along its LED's strip, its beam (down its -z) out of its face
FIXTURE_FROM_LED = np.diag([1.0, -1.0, -1.0])
# an LED whose way isn't worked out faces the first camera
FACING_THE_CAMERA = facing((0.0, 0.0, 1.0))
# turns a vector, or a rotation's columns, onto MVR's axes
MVR_AXES = mvr_axes(np.eye(3)).T


def fixture_orientations(led_map: LedMap) -> np.ndarray:
    """(n, 3, 3): how each LED's fixture is turned, on the map's own axes:
    its columns where the fixture's x, y and z point."""
    orientations = led_map.orientations.copy()
    orientations[~orientations.any(axis=(1, 2))] = FACING_THE_CAMERA
    return orientations @ FIXTURE_FROM_LED


def placements(led_map: LedMap) -> tuple[np.ndarray, np.ndarray]:
    """Where each LED's fixture is, in mm, and how it is turned: (n, 3) and
    (n, 3, 3), on MVR's axes."""
    positions = mvr_axes(led_map.positions) * MM_PER_UNIT
    return positions, MVR_AXES @ fixture_orientations(led_map)


def matrix_text(rotation: np.ndarray, offset) -> str:
    """{u}{v}{w}{o}: where the fixture's x, y and z point, then where it is, in mm."""
    columns = [rotation[:, 0], rotation[:, 1], rotation[:, 2], offset]
    return "".join(
        "{" + ",".join(f"{float(value):.6f}" for value in column) + "}"
        for column in columns
    )


def dmx_address(led_id: int, fixture: FixtureType) -> int:
    """The absolute address MVR wants, (universe - 1) * 512 + address, for an
    LED patched by id: a gap in the map keeps its channels."""
    universe = FIRST_UNIVERSE + led_id // fixture.per_universe
    address = (led_id % fixture.per_universe) * fixture.footprint + 1
    return (universe - 1) * UNIVERSE_SIZE + address


def stable_uuid(*parts) -> str:
    return str(uuid.uuid5(UUID_NAMESPACE, "/".join(str(p) for p in parts))).upper()


# ----------------------------------------------------------------- the file


def provider_version() -> str:
    try:
        return importlib.metadata.version("marimapper")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def scene_xml(led_map: LedMap, project: str, fixture: FixtureType) -> bytes:
    root = ET.Element(
        "GeneralSceneDescription",
        verMajor=str(MVR_VERSION[0]),
        verMinor=str(MVR_VERSION[1]),
        provider="MariMapper",
        providerVersion=provider_version(),
    )
    scene = ET.SubElement(root, "Scene")
    layers = ET.SubElement(scene, "Layers")
    layer = ET.SubElement(
        layers, "Layer", uuid=stable_uuid(project), name=project or "MariMapper"
    )
    children = ET.SubElement(layer, "ChildList")

    positions, rotations = placements(led_map)

    for led_id, position, rotation in zip(
        led_map.ids, positions, rotations, strict=True
    ):
        led_id = int(led_id)
        placed = ET.SubElement(
            children,
            "Fixture",
            uuid=stable_uuid(project, led_id),
            name=f"Pixel {led_id}",
        )
        ET.SubElement(placed, "Matrix").text = matrix_text(rotation, position)
        ET.SubElement(placed, "GDTFSpec").text = fixture.filename
        ET.SubElement(placed, "GDTFMode").text = fixture.mode
        addresses = ET.SubElement(placed, "Addresses")
        ET.SubElement(addresses, "Address", attrib={"break": "0"}).text = str(
            dmx_address(led_id, fixture)
        )
        ET.SubElement(placed, "FixtureID").text = str(led_id)
        ET.SubElement(placed, "FixtureIDNumeric").text = str(led_id)
        ET.SubElement(placed, "UnitNumber").text = "0"

    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def mvr_file(led_map: LedMap, project: str, fixture: FixtureType = None) -> bytes:
    """The zip: the scene, and beside it the GDTF file its fixtures name."""
    fixture = fixture or fixture_type()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(SCENE_FILE, scene_xml(led_map, project, fixture))
        archive.write(fixture.path, fixture.filename)
    return buffer.getvalue()
