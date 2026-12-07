"""Projects on disk: one .marimapper file each, holding the saved state."""

import json
import os
import re
import string
import sys
import time
import unicodedata
from pathlib import Path

SUFFIX = ".marimapper"

# Windows: os.replace fails while an indexer or scanner holds the file
SAVE_ATTEMPTS = 5
SAVE_RETRY_SECONDS = 0.05


def data_directory() -> Path:
    """Where this platform keeps an application's own files."""
    if sys.platform == "win32":
        root = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        root = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"

    return Path(root) / "marimapper" / "projects"


_directory = data_directory()


def projects_directory() -> Path:
    return _directory


def use_directory(path) -> Path:
    """Keep projects somewhere else, as --projects asks."""
    global _directory
    # absolute, so the welcome screen says where it really is
    _directory = Path(path).expanduser().resolve()
    return _directory


def _root(directory) -> Path:
    return Path(directory) if directory is not None else _directory


def _replace(source: Path, destination: Path) -> None:
    for attempt in range(SAVE_ATTEMPTS):
        try:
            os.replace(source, destination)
            return
        except PermissionError:
            if attempt == SAVE_ATTEMPTS - 1:
                raise
            time.sleep(SAVE_RETRY_SECONDS)


def slugify(value, allow_unicode=False):
    """
    Taken from https://github.com/django/django/blob/master/django/utils/text.py
    Convert to ASCII if 'allow_unicode' is False. Convert spaces or repeated
    dashes to single dashes. Remove characters that aren't alphanumerics,
    underscores, or hyphens. Convert to lowercase. Also strip leading and
    trailing whitespace, dashes, and underscores.
    """
    value = str(value)
    if allow_unicode:
        value = unicodedata.normalize("NFKC", value)
    else:
        value = (
            unicodedata.normalize("NFKD", value)
            .encode("ascii", "ignore")
            .decode("ascii")
        )
    value = re.sub(r"[^\w\s-]", "", value.lower())
    return re.sub(r"[-\s]+", "-", value).strip("-_")


# what a project name may be made of: it is the file's name, so nothing a
# filesystem treats specially, and nothing to be stripped out behind your back
NAME_CHARACTERS = set(string.ascii_letters + string.digits + "-_")
NAME_LENGTH = 64


def name_problem(name: str, current: str = "", directory=None) -> str:
    """Why this can't be a project's name, or "" when it can. Empty says
    nothing: there is nothing wrong with a box not filled in yet.

    current: the project being renamed, whose own name it already has.
    """
    if name == "":
        return ""
    bad = sorted(set(name) - NAME_CHARACTERS)
    if bad:
        return "Project name only supports letters, numbers, - and _"
    if len(name) > NAME_LENGTH:
        return "Project name is too long"
    if name == current:
        return "Project name is already taken"
    # without regard to case, as Windows and macOS see file names
    taken = {other.lower() for other in list_projects(directory)} - {current.lower()}
    if name.lower() in taken:
        return "Project name is already taken"
    return ""


def name_usable(name: str, current: str = "", directory=None) -> bool:
    return name != "" and not name_problem(name, current, directory)


class BadName(ValueError):
    """A project name that cannot be a file in the projects directory."""


def path_for(name: str, directory=None) -> Path:
    """The project's file. Names are flat: a separator would write anywhere."""
    root = _root(directory)
    path = root / (name + SUFFIX)

    if path.parent != root:
        raise BadName(f"'{name}' is not a project name")

    return path


def list_projects(directory=None) -> list:
    """Every project's name, the most recently saved first, then by name."""
    root = _root(directory)
    root.mkdir(parents=True, exist_ok=True)

    found = []
    for filename in os.listdir(root):
        path = root / filename
        if filename.endswith(SUFFIX) and path.is_file():
            found.append((-path.stat().st_mtime, filename[: -len(SUFFIX)]))
    return [name for _newest, name in sorted(found)]


# example projects shipped with the package: offered on the welcome screen and
# copied into the projects folder to open, never opened where they're
# installed, as every change is saved
EXAMPLES = Path(__file__).parent.parent / "examples"


def list_examples() -> list:
    """The shipped examples' names."""
    return sorted(path.stem for path in EXAMPLES.glob("*" + SUFFIX))


def free_name(wanted: str, directory=None) -> str:
    """wanted, or wanted-2, wanted-3...: the first not already taken."""
    name, count = wanted, 1
    while not name_usable(name, directory=directory):
        count += 1
        name = f"{wanted}-{count}"
    return name


def copy_example(example: str, directory=None) -> str:
    """Copy a shipped example into the projects folder, under a name of its
    own. Returns that name."""
    with open(EXAMPLES / (example + SUFFIX), "r") as file:
        contents = json.load(file)
    name = free_name(example, directory)
    contents["name"] = name
    save(name, contents, directory)
    return name


def exists(name: str, directory=None) -> bool:
    return path_for(name, directory).is_file()


def load(name: str, directory=None) -> dict:
    with open(path_for(name, directory), "r") as file:
        return json.load(file)


def save(name: str, contents: dict, directory=None) -> None:
    """Write the project atomically, so an interrupted save can't truncate it."""
    path = path_for(name, directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")

    with open(tmp_path, "w") as file:
        file.write(json.dumps(contents, sort_keys=True, indent=4))

    _replace(tmp_path, path)


def rename(old: str, new: str, directory=None) -> None:
    """Rename a project, inside the file as well as on it. Copied before removed."""
    contents = load(old, directory)
    contents["name"] = new
    if old.lower() == new.lower():
        # only the case: one file on Windows and macOS, so saving as the new
        # name and deleting the old would delete both. Renamed in place.
        save(old, contents, directory)
        os.replace(path_for(old, directory), path_for(new, directory))
        return
    save(new, contents, directory)
    delete(old, directory)


def delete(name: str, directory=None) -> None:
    """Remove the project file, and only that."""
    os.remove(path_for(name, directory))
