"""Which LED drivers there are, and what each one needs to be told.

A driver may also offer a map to its controller, both optional:

upload_map(self, positions)          send it to the connected controller
download_map(positions, led_count)   a staticmethod -> (filename, bytes)

positions is {led_id: (x, y, z)}, the map as shown. A custom driver is a
file named on the command line, offered under the file's own name.
"""

from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Callable

from marimapper.backends.artnet import artnet_backend
from marimapper.backends.custom import custom_backend
from marimapper.backends.dummy import dummy_backend
from marimapper.backends.fadecandy import fadecandy_backend
from marimapper.backends.fcmega import fcmega_backend
from marimapper.backends.pixelblaze import pixelblaze_backend
from marimapper.backends.wled import wled_backend
from marimapper.ui.settings import Setting


@dataclass(frozen=True)
class BackendSpec:
    """One LED driver. The name is saved in projects, so do not rename it."""

    name: str
    build: Callable
    settings: tuple = field(default_factory=tuple)
    # the driver's class, or something that loads it, for what it offers
    driver: object = None

    def factory(self, values: dict) -> partial:
        return self.build(**{s.name: values[s.name] for s in self.settings})

    def driver_class(self):
        """The driver's class, without connecting to anything. None if unknown."""
        if self.driver is None or isinstance(self.driver, type):
            return self.driver
        try:
            return self.driver()
        except Exception:  # a custom file that will not load offers nothing
            return None

    def offers(self, method: str) -> bool:
        return callable(getattr(self.driver_class(), method, None))

    def download_label(self) -> str:
        return f"{self.name} map"


UPLOAD = "upload_map"
DOWNLOAD = "download_map"


BACKENDS = (
    BackendSpec(
        "Dummy",
        dummy_backend.factory,
        driver=dummy_backend.Backend,
        settings=(
            Setting(
                "led_count",
                "Simulated LEDs",
                0,
                "How many LEDs to pretend to have, for trying out a scan "
                "without hardware.",
            ),
        ),
    ),
    BackendSpec(
        "PixelBlaze",
        pixelblaze_backend.factory,
        (Setting("server", "Server", "4.3.2.1", "The Pixelblaze's IP address."),),
        driver=pixelblaze_backend.Backend,
    ),
    BackendSpec("FCMega", fcmega_backend.factory, driver=fcmega_backend.Backend),
    BackendSpec(
        "WLED",
        wled_backend.factory,
        (Setting("server", "Server", "4.3.2.1", "The WLED controller's IP address."),),
        driver=wled_backend.Backend,
    ),
    BackendSpec(
        "FadeCandy",
        fadecandy_backend.factory,
        (
            Setting("server", "Server", "localhost:7890", "host:port of the server."),
            Setting(
                "led_count",
                "LEDs",
                fadecandy_backend.DEFAULT_LED_COUNT,
                "How many LEDs the server drives: 64 per output, 512 on one board.",
            ),
        ),
        driver=fadecandy_backend.Backend,
    ),
    BackendSpec(
        "ArtNet",
        artnet_backend.factory,
        (
            Setting("fixture_count", "Fixtures", 160),
            Setting("base_universe", "Base universe", 0),
            Setting("channels_per_fixture", "Channels per fixture", 4),
            Setting("server", "Server", "255.255.255.255"),
            Setting("broadcast", "Broadcast", False),
        ),
        driver=artnet_backend.Backend,
    ),
)

BY_NAME = {spec.name: spec for spec in BACKENDS}


def downloads() -> list:
    """Every driver offering a map download, whichever one is in use."""
    return [spec for spec in BACKENDS if spec.offers(DOWNLOAD)]


def by_download_label(label: str):
    return next((s for s in downloads() if s.download_label() == label), None)


def use_custom_backend(path) -> str:
    """Offer a driver from a file, first in the list. Returns its name."""
    global BACKENDS, BY_NAME

    path = Path(path)
    spec = BackendSpec(
        path.stem,
        lambda **values: custom_backend.factory(path, **values),
        settings=custom_backend.settings_of(path),
        driver=lambda: custom_backend.load_custom_class(path),
    )

    # named twice, the file is offered once: its newest reading
    BACKENDS = (spec,) + tuple(found for found in BACKENDS if found.name != spec.name)
    BY_NAME = {found.name: found for found in BACKENDS}
    return spec.name
