"""Gathers what the 3D scene is drawn from, at most ten times a second."""

import time
from collections import Counter

import numpy as np

from marimapper import palette
from marimapper.led import get_color
from marimapper.scene import SceneRenderer, Shown, UnplacedView
from marimapper.ui import scans
from marimapper.utils import Same, same_each

SCENE_SECONDS = 0.1


class Seen:
    """Which LEDs each enabled scan saw, and what became of each LED: for
    colouring a camera's dots and judging its overlap with the others."""

    def __init__(self, leds_by_view: dict, leds_3d):
        self.leds_by_view = leds_by_view  # view id -> led ids, in detection order
        self.cameras = Counter()  # led id -> how many enabled cameras saw it
        for led_ids in leds_by_view.values():
            self.cameras.update(set(led_ids))
        self.info = leds_3d.info()

    def overlap(self, view_id: int) -> int:
        """Its LEDs that another enabled camera saw too."""
        led_ids = set(self.leds_by_view.get(view_id, ()))
        return sum(1 for led_id in led_ids if self.cameras[led_id] >= 2)

    def color(self, led_id: int) -> list:
        info = self.info.get(led_id)
        if info is not None:
            return get_color(info)
        return palette.RED if self.cameras[led_id] >= 2 else palette.YELLOW

    def dot_colors(self, view_id: int) -> np.ndarray:
        led_ids = self.leds_by_view.get(view_id, ())
        return np.array([self.color(led_id) for led_id in led_ids], dtype=np.uint8)


class SceneFeed:
    def __init__(self, app, scene: SceneRenderer):
        self._app = app
        self._state = app.state
        self._scene = scene
        self._drawn_at = 0.0
        self._seen_for = None
        self._seen = None

    def draw(self) -> None:
        if time.time() - self._drawn_at < SCENE_SECONDS:
            return  # whatever changed will still be there in a moment

        self._drawn_at = time.time()
        self._scene.render(
            self._app.mapping.leds_3d,
            self.unplaced_views(),
            self.scan_views(),
            disabled=self.disabled_views(),
            shown=self.shown(),
            models=self._app.fixtures.models(),
            selected=self._app.selection.led_ids(),
        )

    def shown(self) -> Shown:
        """What the View folder says to draw."""
        state = self._state
        return Shown(
            cameras=state.show_cameras,
            camera_names=state.show_camera_names,
            strips=state.show_strips,
            normals=state.show_normals,
            fixtures=state.show_fixtures,
            floor_grid=state.show_floor_grid,
            camera_scale=state.camera_scale,
            label_scale=state.label_scale,
            led_scale=state.led_scale,
            normal_scale=state.normal_scale,
        )

    def seen(self) -> Seen:
        """Worked out again only when the map, the scans or the capture change."""
        mapping, scanning = self._app.mapping, self._app.scanning
        active = self._state.active_scans()
        capture = scanning.capture
        key = (
            Same(mapping.leds_3d),
            same_each(active),
            None if capture is None else (capture.view_id, capture.found()),
        )
        if self._seen is None or key != self._seen_for:
            leds_by_view = {
                scan.view_id: [d.led_id for d in scan.detections] for scan in active
            }
            if capture is not None:
                leds_by_view[capture.view_id] = [d.led_id for d in capture.detections]
            self._seen_for = key
            self._seen = Seen(leds_by_view, mapping.leds_3d)
        return self._seen

    def view(self, view_id: int, points, label: str, active=False) -> UnplacedView:
        """An enabled scan's camera, its dots each in its LED's colour."""
        seen = self.seen()
        return UnplacedView(
            view_id,
            points,
            overlap=seen.overlap(view_id),
            label=label,
            active=active,
            dot_colors=seen.dot_colors(view_id),
        )

    def unplaced_views(self) -> list:
        """The scans the reconstruction has no pose for, in view-id order."""
        mapping, scanning = self._app.mapping, self._app.scanning
        placed = mapping.placed_view_ids()

        return [
            self.view(
                view_id,
                scanning.points(view_id),
                scanning.name(view_id),
                active=scanning.is_capture(view_id),
            )
            for view_id in scans.unplaced(self._state, placed, scanning.capturing())
        ]

    def disabled_views(self) -> list:
        """The scans turned off, parked at the side with what they saw, in grey."""
        scanning = self._app.scanning
        return [
            UnplacedView(
                scan.view_id,
                scanning.kept_points(scan),
                label=scans.name_of(scan),
                disabled=True,
                dot_colors=np.full((len(scan.detections), 3), palette.GREY, np.uint8),
            )
            for scan in self._state.scans
            if not scan.enabled
        ]

    def scan_views(self) -> dict:
        """What every enabled scan saw, and the scan in flight, by view id."""
        scanning = self._app.scanning
        views = {
            scan.view_id: self.view(
                scan.view_id, scanning.kept_points(scan), scans.name_of(scan)
            )
            for scan in self._state.active_scans()
        }

        # a live map can place it before it is kept
        capturing = scanning.capturing()
        if capturing is not None:
            views[capturing] = self.view(
                capturing,
                scanning.points(capturing),
                scanning.name(capturing),
                active=True,
            )
        return views
