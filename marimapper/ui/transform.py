"""Where somebody has dragged the map: saved, and applied to exports."""

from dataclasses import dataclass

import numpy as np
import viser.transforms as viser_transforms

from marimapper.led import LedMap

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


def applied(led_map: LedMap, transform: Transform) -> LedMap:
    """The map turned and moved as the handle has it; the original is left alone."""
    if transform is None or transform.is_identity():
        return led_map

    rotation = viser_transforms.SO3(np.array(transform.wxyz)).as_matrix()
    return led_map.changed(
        positions=led_map.positions @ rotation.T + np.array(transform.position),
        orientations=rotation @ led_map.orientations,
    )
