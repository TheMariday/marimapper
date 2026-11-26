"""Where somebody has dragged the map: saved, and applied to exports."""

from copy import copy
from dataclasses import dataclass

import numpy as np
import viser.transforms as viser_transforms

from marimapper.led import LED3D

ORIGIN = (0.0, 0.0, 0.0)
IDENTITY_WXYZ = (1.0, 0.0, 0.0, 0.0)


@dataclass
class Transform:

    position: tuple = ORIGIN
    wxyz: tuple = IDENTITY_WXYZ

    def __post_init__(self):
        """Plain floats: numpy from viser and lists from a file must compare equal."""
        self.position = _numbers(self.position, 3, "position")
        self.wxyz = _numbers(self.wxyz, 4, "wxyz")

    def is_identity(self) -> bool:
        return self.position == ORIGIN and self.wxyz == IDENTITY_WXYZ


def _numbers(value, how_many: int, what: str) -> tuple:
    try:
        settled = tuple(float(v) for v in value)
    except (TypeError, ValueError):
        raise ValueError(f"a transform's {what} is {value!r}") from None

    if len(settled) != how_many:
        raise ValueError(f"a transform's {what} needs {how_many} numbers")

    return settled


def identity() -> Transform:
    return Transform()


def applied(leds: list, transform: Transform) -> list:
    """Transformed copies of the LEDs; the originals are left alone."""
    if transform is None or transform.is_identity():
        return leds

    rotation = viser_transforms.SO3(np.array(transform.wxyz))
    offset = np.array(transform.position)

    moved = []
    for led in leds:
        carried = LED3D(led.led_id)
        carried.views = led.views
        carried.detections = led.detections
        carried.merged = led.merged
        carried.interpolated = led.interpolated
        carried.point = copy(led.point)

        # an LED never placed sits at the origin; moving it would invent a position
        if led.has_position():
            carried.point.position = rotation.apply(led.point.position) + offset
            carried.point.normal = rotation.apply(led.point.normal)

        moved.append(carried)

    return moved
