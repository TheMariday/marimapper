"""The LEDs picked out, by clicking them in the 3D view, dragging a box round
them, or typing a range. One selection for the whole app, kept as the text
the range box shows: state.selected_leds. Not saved.
"""

from dataclasses import dataclass

import numpy as np
import viser.transforms as viser_transforms

from marimapper.ui import ranges


@dataclass(frozen=True)
class Eye:
    """Where a browser is looking from, when it was asked."""

    position: tuple
    wxyz: tuple  # as viser and opencv have it: +z ahead, +y down the picture
    fov: float  # up and down, in radians
    aspect: float  # width over height

    @classmethod
    def of(cls, camera) -> "Eye":
        return cls(
            tuple(map(float, camera.position)),
            tuple(map(float, camera.wxyz)),
            float(camera.fov),
            float(camera.aspect),
        )


def on_screen(positions: np.ndarray, eye: Eye) -> np.ndarray:
    """(n, 2): where each is on the screen, (0, 0) its top left and (1, 1) its
    bottom right. NaN for one behind the eye."""
    rotation = viser_transforms.SO3(np.array(eye.wxyz)).as_matrix()
    seen = (np.asarray(positions, dtype=float) - eye.position) @ rotation
    ahead = np.where(seen[:, 2] > 1e-6, seen[:, 2], np.nan)
    half = np.tan(eye.fov / 2)
    return np.column_stack(
        (
            0.5 + seen[:, 0] / ahead / (2 * half * eye.aspect),
            0.5 + seen[:, 1] / ahead / (2 * half),
        )
    )


class Selection:
    def __init__(self, app):
        self._app = app
        self._state = app.state

    def led_ids(self) -> tuple:
        """Every LED selected, in order. None of them while the text in the
        range box is wrong."""
        return ranges.parse_cached(self._state.selected_leds)

    def select(self, led_ids) -> None:
        self._state.selected_leds = ranges.to_text(led_ids)

    def clear(self) -> None:
        self._state.selected_leds = ""

    def toggle(self, led_id: int) -> None:
        self.select(set(self.led_ids()) ^ {led_id})

    def add_box(self, corner, opposite, eye: Eye) -> None:
        """Every LED in this box on the screen, those behind others too."""
        leds = self._app.mapping.map_as_shown()
        if not len(leds):
            return
        low, high = np.minimum(corner, opposite), np.maximum(corner, opposite)
        at = on_screen(leds.positions, eye)
        inside = np.all((at >= low) & (at <= high), axis=1)  # NaN is never in
        self.select(set(self.led_ids()) | {int(i) for i in leds.ids[inside]})
