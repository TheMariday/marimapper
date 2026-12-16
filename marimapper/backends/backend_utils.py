"""Which LED backends there are, and how any one of them is read, built and checked.

A backend is a class called Backend, built in or from a python file named on
the command line. Both are handled the same way here: the only difference is
where the class comes from.

name                           the dropdown's name for it, saved in projects
settings                       [(name, label, default, hint, choices)]: a box each,
                               handed to __init__ by name on Connect
light(self, led_id: int | None)  that LED lit and every other one out; None: all out

or instead of light, as every V3 backend has:

set_led(self, led_index, on)   one LED on or off, driven through SetLed

and, optionally:

upload_map(self, positions)    send the map to the connected controller
download_map(positions)        a staticmethod -> (filename, bytes)
close(self)                    let go of a port or a thread, on Disconnect

positions is {led_id: (x, y, z)}, the map as shown.
"""

import importlib.util
import os
from dataclasses import dataclass, field
from functools import lru_cache, partial
from inspect import signature
from pathlib import Path

from marimapper.backends import artnet, fadecandy, fcmega, pixelblaze, pixlite, wled
from marimapper.ui.settings import Setting

UPLOAD = "upload_map"
DOWNLOAD = "download_map"


# ------------------------------------------------- any Backend class at all


def settings_of(driver_class) -> tuple:
    """The boxes a Backend asks for: one for each (name, label, default, hint,
    choices) in its settings attribute, the hint and choices being optional."""
    asked = getattr(driver_class, "settings", ()) if driver_class else ()
    return tuple(Setting(*each) for each in asked)


def resolve(driver):
    """The class itself, from a class or something that loads one."""
    return driver if isinstance(driver, type) else driver()


def build(driver, values: dict = None):
    """Build the backend from what was typed into its boxes, and check it.

    driver is the class, or something that loads it, such as a custom file:
    loaded here, so a file that won't load is said on Connect like anything else.
    """
    backend = resolve(driver)(**(values or {}))
    try:
        check(backend)
    except Exception:
        # it may hold a port or a thread already, and nobody else has it to close
        close = getattr(backend, "close", None)
        if callable(close):
            try:
                close()
            except Exception:  # the check's failure is the one to say
                pass
        raise
    return backend


def check(backend) -> None:
    """Raise, saying why, if this isn't something Marimapper can drive:
    light(led_id), or set_led(led_index, on) as every V3 backend has."""
    if callable(getattr(backend, "light", None)):
        if len(signature(backend.light).parameters) != 1:
            raise RuntimeError(
                "Your backend light function should only take one argument"
            )
        return

    if not callable(getattr(backend, "set_led", None)):
        raise RuntimeError(
            "Your backend needs a light(led_id) function, "
            "or a set_led(led_index, on) one"
        )

    if len(signature(backend.set_led).parameters) != 2:
        raise RuntimeError(
            "Your backend set_led function should only take two arguments"
        )


# --------------------------------------- a Backend from a file, for --custom-backend


@lru_cache(maxsize=None)
def load_custom_class(backend_file: Path):
    """The Backend class in the file, without building one.

    Enough to ask what it offers -- a map download, say -- before anything
    is connected. Read once per file.
    """
    if not os.path.isfile(backend_file):
        raise RuntimeError(f"path {backend_file} does not exist")

    spec = importlib.util.spec_from_file_location("custom_backend", backend_file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    return module.Backend


def load_custom_backend(backend_file: Path, values: dict = None):
    return build(load_custom_class(Path(backend_file)), values)


# ------------------------------------------------------ the dropdown's entries


@dataclass(frozen=True)
class BackendSpec:
    """One entry in the Backend type dropdown. The name is saved in projects,
    so do not rename it."""

    name: str
    # the Backend class, or something that loads it, such as a custom file
    driver: object = None
    # from a file named on the command line
    custom: bool = False
    # what its settings attribute asks for, read once: each is a box
    settings: tuple = field(init=False)

    def __post_init__(self):
        object.__setattr__(self, "settings", settings_of(self.driver_class()))

    def factory(self, values: dict) -> partial:
        """The backend, ready to build from what was typed in: built in the
        Connecting job, so anything it refuses is said from there."""
        typed = {s.name: values[s.name] for s in self.settings}
        return partial(build, self.driver, typed)

    def driver_class(self):
        """The Backend class, without connecting to anything. None if unknown."""
        if self.driver is None:
            return None
        try:
            return resolve(self.driver)
        except Exception:  # a custom file that will not load offers nothing
            return None

    def offers(self, method: str) -> bool:
        return callable(getattr(self.driver_class(), method, None))

    def download_label(self) -> str:
        return f"{self.name} map"


BACKENDS = tuple(
    BackendSpec(driver.name, driver)
    for driver in (
        pixelblaze.Backend,
        fcmega.Backend,
        wled.Backend,
        fadecandy.Backend,
        artnet.Backend,
        pixlite.Backend,
    )
)

BY_NAME = {spec.name: spec for spec in BACKENDS}


def downloads() -> list:
    """Every backend offering a map download, whichever one is in use."""
    return [spec for spec in BACKENDS if spec.offers(DOWNLOAD)]


def by_download_label(label: str):
    return next((s for s in downloads() if s.download_label() == label), None)


def use_custom_backend(path) -> str:
    """Offer a backend from a file, first in the list. Returns its name: its
    own, or the file's when it doesn't give one."""
    global BACKENDS, BY_NAME

    path = Path(path)
    try:
        name = getattr(load_custom_class(path), "name", None) or path.stem
    except Exception:  # Connect says what's wrong with it
        name = path.stem
    spec = BackendSpec(
        str(name),
        driver=lambda: load_custom_class(path),
        custom=True,
    )

    # named twice, the file is offered once: its newest reading
    BACKENDS = (spec,) + tuple(found for found in BACKENDS if found.name != spec.name)
    BY_NAME = {found.name: found for found in BACKENDS}
    return spec.name
