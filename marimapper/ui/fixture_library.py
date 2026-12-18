"""The GDTF files there are to choose from: a folder of them, beside the
projects folder, and the pixel that comes with Marimapper."""

import logging
from pathlib import Path

from marimapper import gdtf
from marimapper.ui import project

logger = logging.getLogger(__name__)


def fixtures_directory() -> Path:
    return project.projects_directory().parent / "fixtures"


def make_directory() -> None:
    """There to put files in. Marimapper runs without it, so failing is only
    logged."""
    try:
        fixtures_directory().mkdir(parents=True, exist_ok=True)
    except OSError as why:
        logger.warning("Can't make the fixtures folder: %s", why)


def title(filename: str) -> str:
    """Advatek@8-bit_RGB@Pre-Release.gdtf as the dropdown offers it: GDTF
    Share's names are maker@fixture@revision, with _ for each space."""
    return Path(filename).stem.replace("@", " ").replace("_", " ").strip()


class FixtureLibrary:
    """Read again by refresh(), so a file dropped in the folder just appears."""

    def __init__(self):
        self._versions: dict = {}  # path -> the version of it last read
        self._read: dict = {}  # path -> its modes, or the BadGdtf it raised
        self.modes: dict = {}  # file name -> {mode name: FixtureType}
        self.refused: dict = {}  # file name -> why it can't be used
        self.refresh()

    def _paths(self) -> list:
        try:
            found = [
                path
                for path in fixtures_directory().iterdir()
                if path.suffix.lower() == gdtf.SUFFIX and path.is_file()
            ]
        except OSError:  # not there, or can't be read
            found = []
        # the bundled pixel first, so one of the same name replaces it
        return [gdtf.BUNDLED] + sorted(found, key=lambda path: path.name.lower())

    def refresh(self) -> bool:
        """Read what is new or changed. True if anything was."""
        versions = {}
        for path in self._paths():
            try:
                versions[path] = gdtf.version_of(path)
            except OSError:
                continue  # gone since it was listed
        if versions == self._versions:
            return False

        read = {}
        for path, version in versions.items():
            if self._versions.get(path) == version:
                read[path] = self._read[path]
                continue
            try:
                read[path] = gdtf.read(path)
            except gdtf.BadGdtf as why:
                logger.warning("%s", why)
                read[path] = why

        self._versions, self._read = versions, read
        self.modes, self.refused = {}, {}
        for path, modes in read.items():
            if isinstance(modes, gdtf.BadGdtf):
                self.refused[path.name] = str(modes)
            else:
                self.modes[path.name] = modes
        return True

    def find(self, filename: str, mode: str):
        """The fixture, or None: no such file now, or no such mode in it."""
        return self.modes.get(filename, {}).get(mode)

    def titles(self) -> dict:
        """What each file is offered as -> its name. Two that would read the
        same are offered as their file names."""
        named = {}
        for filename in self.modes:
            named.setdefault(title(filename), []).append(filename)
        return {
            (said if len(files) == 1 else filename): filename
            for said, files in named.items()
            for filename in files
        }
