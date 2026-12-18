"""Patching LEDs as fixtures: what the Fixtures tab asks for, and what the 3D
view and the MVR export need back."""

import time

from marimapper import gdtf
from marimapper.scene import Model
from marimapper.ui import patching
from marimapper.ui.fixture_library import FixtureLibrary
from marimapper.utils import Same

# how often the folder is looked at for files added, changed or taken away
REFRESH_SECONDS = 1.0


class Fixtures:
    def __init__(self, app):
        self._app = app
        self._state = app.state
        self.library = FixtureLibrary()
        self._looked_at = time.time()
        self._models_for = None
        self._models: tuple = ()

    def tick(self) -> None:
        if time.time() - self._looked_at < REFRESH_SECONDS:
            return
        self._looked_at = time.time()
        if self.library.refresh():
            self._app.redraw()

    def assign(self, filename: str, mode: str) -> None:
        """The selected LEDs become this fixture, and are selected no more."""
        self._state.patches = patching.patched(
            self._state.patches, self._app.selection.led_ids(), filename, mode
        )
        self._app.selection.clear()

    def remove(self, led_ids) -> None:
        """These LEDs go back to having no fixture."""
        self._state.patches = patching.without(self._state.patches, led_ids)

    def remove_selected(self) -> None:
        self.remove(self._app.selection.led_ids())
        self._app.selection.clear()

    def models(self) -> tuple:
        """What the 3D view draws in place of a sphere, and for which LEDs.
        The same tuple until a patch or a file changes."""
        key = (Same(self._state.patches), Same(self.library.modes))
        if self._models_for != key:
            leds = {}
            for led_id, fixture in patching.resolved(
                self._state.patches, self.library
            ).items():
                leds.setdefault(fixture, set()).add(led_id)
            self._models = tuple(
                Model(gdtf.shape_of(fixture), frozenset(led_ids))
                for fixture, led_ids in leds.items()
            )
            self._models_for = key
        return self._models
