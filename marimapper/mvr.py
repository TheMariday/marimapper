"""The map as an MVR scene: a fixture per LED given one, for lighting desks and
visualisers.

MVR (DIN SPEC 15801) is a zip holding GeneralSceneDescription.xml and the GDTF
file of every fixture type it places. Its scene is right-handed and z-up, in
millimetres. A GDTF beam shines down its fixture's -z.
"""

import importlib.metadata
import io
import uuid
import xml.etree.ElementTree as ET
import zipfile

import numpy as np

from marimapper.gdtf import UNIVERSE_SIZE
from marimapper.led import LedMap, facing

# the map has no size of its own: call each unit this many millimetres
MM_PER_UNIT = 25.0

# MVR counts universes from 1: LED 0 is patched at universe 1, address 1
FIRST_UNIVERSE = 1
# an LED with no fixture is still wired in: RGB, kept for it
UNASSIGNED_CHANNELS = 3

MVR_VERSION = (1, 6)
SCENE_FILE = "GeneralSceneDescription.xml"

# uuids made from the project and LED, so exporting again gives the same fixtures
UUID_NAMESPACE = uuid.UUID("6f1b0a52-6b8e-4d0f-9a43-5c2a1d7e9b10")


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


def addresses(ids, fixtures: dict) -> dict:
    """led id -> the absolute address MVR wants, (universe - 1) * 512 + address.

    Packed in id order from LED 0, as the strip is wired, each whole in one
    universe. An LED with no fixture keeps UNASSIGNED_CHANNELS, and one the
    map is missing as many as the LED before it, so neither moves the rest.

    ids: the LEDs in the map. fixtures: led id -> its FixtureType.
    """
    mapped = {int(led_id) for led_id in ids}
    found, universe, used = {}, FIRST_UNIVERSE, 0
    channels = UNASSIGNED_CHANNELS
    for led_id in range(max(mapped, default=-1) + 1):
        if led_id in fixtures:
            channels = fixtures[led_id].footprint
        elif led_id in mapped:
            channels = UNASSIGNED_CHANNELS
        if used + channels > UNIVERSE_SIZE:
            universe, used = universe + 1, 0
        found[led_id] = (universe - 1) * UNIVERSE_SIZE + used + 1
        used += channels
    return found


def stable_uuid(*parts) -> str:
    return str(uuid.uuid5(UUID_NAMESPACE, "/".join(str(p) for p in parts))).upper()


# ----------------------------------------------------------------- the file


def provider_version() -> str:
    try:
        return importlib.metadata.version("marimapper")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def scene_xml(led_map: LedMap, project: str, fixtures: dict) -> bytes:
    """A fixture for each LED in both the map and fixtures."""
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
    patched = addresses(led_map.ids, fixtures)

    for led_id, position, rotation in zip(
        led_map.ids, positions, rotations, strict=True
    ):
        led_id = int(led_id)
        fixture = fixtures.get(led_id)
        if fixture is None:
            continue
        placed = ET.SubElement(
            children,
            "Fixture",
            uuid=stable_uuid(project, led_id),
            name=f"LED {led_id}",
        )
        ET.SubElement(placed, "Matrix").text = matrix_text(rotation, position)
        ET.SubElement(placed, "GDTFSpec").text = fixture.filename
        ET.SubElement(placed, "GDTFMode").text = fixture.mode
        its_addresses = ET.SubElement(placed, "Addresses")
        ET.SubElement(its_addresses, "Address", attrib={"break": "0"}).text = str(
            patched[led_id]
        )
        ET.SubElement(placed, "FixtureID").text = str(led_id)
        ET.SubElement(placed, "FixtureIDNumeric").text = str(led_id)
        ET.SubElement(placed, "UnitNumber").text = "0"

    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def mvr_file(led_map: LedMap, project: str, fixtures: dict) -> bytes:
    """The zip: the scene, and beside it each GDTF file its fixtures name.

    fixtures: led id -> its FixtureType. An LED not in it is left out."""
    mapped = {int(led_id) for led_id in led_map.ids}
    files = {
        fixture.filename: fixture.path
        for led_id, fixture in fixtures.items()
        if led_id in mapped
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(SCENE_FILE, scene_xml(led_map, project, fixtures))
        for filename, path in sorted(files.items()):
            archive.write(path, filename)
    return buffer.getvalue()
