"""Gathers what the 3D scene is drawn from, at most ten times a second."""

import time

from marimapper.scene import SceneRenderer, UnplacedView
from marimapper.ui import scans

SCENE_SECONDS = 0.1


class SceneFeed:
    def __init__(self, app, scene: SceneRenderer):
        self._app = app
        self._state = app.state
        self._scene = scene
        self._drawn_at = 0.0

    def draw(self) -> None:
        if time.time() - self._drawn_at < SCENE_SECONDS:
            return  # whatever changed will still be there in a moment

        self._drawn_at = time.time()
        self._scene.render(
            self._app.mapping.leds_3d, self.unplaced_views(), self.scan_views()
        )

    def unplaced_views(self) -> list:
        """The scans the reconstruction has no pose for, in view-id order."""
        mapping, scanning = self._app.mapping, self._app.scanning
        placed = mapping.placed_view_ids()

        # left out by a finished reconstruction, with none still running
        judged = bool(mapping.leds_3d) and not self._state.reconstructing

        return [
            UnplacedView(
                view_id,
                scanning.points(view_id),
                failed=judged,
                label=scanning.name(view_id),
            )
            for view_id in scans.unplaced(self._state, placed, scanning.capturing())
        ]

    def scan_views(self) -> dict:
        """What every enabled scan saw, by view id, placed or not."""
        scanning = self._app.scanning
        return {
            scan.view_id: UnplacedView(
                scan.view_id,
                scanning.kept_points(scan),
                label=scans.name_of(scan),
            )
            for scan in self._state.active_scans()
        }
