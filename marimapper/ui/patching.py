"""Which LEDs are patched as which fixture: saved by LED id, so it outlives a
reconstruction, and an LED the map is missing keeps its fixture."""

from dataclasses import dataclass

from marimapper.ui import ranges


@dataclass(frozen=True)
class Patch:
    """The LEDs that are one GDTF in one mode. Never changed in place."""

    gdtf: str  # its file name, in the fixtures folder
    mode: str
    leds: str  # "0-49,100"

    def __post_init__(self):
        """A project file can say anything: refused before it is half loaded."""
        ranges.parse(self.leds)

    @property
    def fixture(self) -> tuple:
        return self.gdtf, self.mode

    def led_ids(self) -> tuple:
        return ranges.parse_cached(self.leds)


def without(patches, led_ids) -> list:
    """The patches with these LEDs taken out of them."""
    gone = set(led_ids)
    kept = []
    for patch in patches:
        left = [led for led in patch.led_ids() if led not in gone]
        if left:
            kept.append(Patch(patch.gdtf, patch.mode, ranges.to_text(left)))
    return kept


def patched(patches, led_ids, gdtf: str, mode: str) -> list:
    """The patches with these LEDs as this fixture, whatever they were before.
    In order of each one's first LED."""
    led_ids = set(led_ids)
    if not led_ids:
        return list(patches)
    kept = []
    for patch in without(patches, led_ids):
        if patch.fixture == (gdtf, mode):
            led_ids.update(patch.led_ids())
        else:
            kept.append(patch)
    kept.append(Patch(gdtf, mode, ranges.to_text(led_ids)))
    return sorted(kept, key=lambda patch: patch.led_ids()[0])


def resolved(patches, library) -> dict:
    """led id -> its FixtureType, for every LED whose GDTF is in the library."""
    found = {}
    for patch in patches:
        fixture = library.find(*patch.fixture)
        if fixture is not None:
            found.update(dict.fromkeys(patch.led_ids(), fixture))
    return found


def missing(patches, library) -> list:
    """The patches whose GDTF, or the mode of it, isn't in the library."""
    return [patch for patch in patches if library.find(*patch.fixture) is None]


def why_missing(patches, library) -> str:
    """Which files, or modes of them, the fixtures folder hasn't got."""
    said = []
    for patch in patches:
        if patch.gdtf in library.modes:
            said.append(f"{patch.gdtf} has no mode called {patch.mode!r} any more.")
        elif patch.gdtf in library.refused:
            said.append(library.refused[patch.gdtf] + ".")
        else:
            said.append(f"{patch.gdtf} is not in the fixtures folder.")
    return " ".join(dict.fromkeys(said))
