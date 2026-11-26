"""Draws an LED map into a viser scene, reconstructed or not.

Scans with no camera pose park in a row to one side, detections on their
image planes. A map and its cameras hang under one node with a gizmo, so
dragging moves them together.
"""

from dataclasses import dataclass, field

import cv2
import numpy as np
import viser

from marimapper.led import LED3D, get_all_views, get_distance

LED_COLOR_GREY = (204, 204, 204)
NORMAL_LENGTH = 0.2
POINT_SIZE = 0.05
# units: neighbouring LEDs sit 1.0 apart after rescaling
FRUSTUM_SCALE = 1.8

ROW_DISTANCE = 4.0
# in camera widths: two leaves one camera of space between each
ROW_CAMERAS_APART = 2.0
# a half turn about the RIGHT axis: about up would hang the image upside down
ROW_ROTATION = (0.0, 1.0, 0.0, 0.0)

UNPLACEABLE_COLOR = (255, 80, 80)

PLANE_PIXELS = 512
PLANE_BACKGROUND = (16, 16, 16)
# one pixel each: LEDs a few pixels apart would merge if wider
DOT_COLOR = (255, 165, 0)  # orange, as a detected-but-unreconstructed LED

# names are drawn on the image plane: viser's add_label breaks the client
# once given a position
NAME_COLOR = (204, 204, 204)
NAME_CORNER = (8, 22)
NAME_SCALE = 0.55

MAP_ROOT = "/map"
GIZMO_SCALE = 2.0

# farther apart than this is a jump across the model, not a run of strip
MAX_STRIP_DISTANCE = 1.50

# a cell is one LED spacing, a section ten
GRID_SIZE = 40.0
GRID_CELL = 1.0
GRID_SECTION = 10.0
GRID_CELL_COLOR = (60, 60, 60)
GRID_SECTION_COLOR = (90, 90, 90)
GRID_PLANE = "xz"


@dataclass
class UnplacedView:
    """A scan with detections but no camera pose. failed: reconstruction left it out."""

    view_id: int
    detections: list = field(default_factory=list)  # (u, v), normalised
    failed: bool = False
    label: str = ""


def detection_image(detections, label: str = "") -> np.ndarray:
    """The detections where they were seen, and the scan's name, for an image plane."""
    image = np.full((PLANE_PIXELS, PLANE_PIXELS, 3), PLANE_BACKGROUND, dtype=np.uint8)

    if label:
        cv2.putText(
            image,
            label,
            NAME_CORNER,
            cv2.FONT_HERSHEY_SIMPLEX,
            NAME_SCALE,
            NAME_COLOR,
            1,
            cv2.LINE_AA,
        )

    for x, y in plane_pixels(detections):
        image[y, x] = DOT_COLOR

    return image


def plane_pixels(detections) -> np.ndarray:
    if not len(detections):
        return np.empty((0, 2), dtype=int)

    return (np.clip(detections, 0.0, 1.0) * (PLANE_PIXELS - 1)).astype(int)


def map_path(index: int = 0) -> str:
    return f"{MAP_ROOT}/{index}"


def frustum_width(camera_fov: int = 60) -> float:
    """A square frustum's image-plane width: 2 * scale * tan(fov/2)."""
    return 2 * FRUSTUM_SCALE * np.tan(np.deg2rad(camera_fov) / 2)


def row_spacing(camera_fov: int = 60) -> float:
    return ROW_CAMERAS_APART * frustum_width(camera_fov)


def row_position(index: int, spacing: float) -> tuple:
    return (index * spacing, 0.0, ROW_DISTANCE)


def strip_segments(leds: list[LED3D]) -> np.ndarray:
    """Index pairs joining each LED to its neighbour on the strip, in linear time."""
    index_of = {led.led_id: index for index, led in enumerate(leds)}

    segments = []
    for index, led in enumerate(leds):
        neighbour = index_of.get(led.led_id + 1)
        if neighbour is None:
            continue
        if get_distance(led, leds[neighbour]) < MAX_STRIP_DISTANCE:
            segments.append((index, neighbour))

    return np.array(segments) if segments else np.empty((0, 2), dtype=int)


class SceneRenderer:

    def __init__(self, scene: viser.SceneApi, camera_fov: int = 60):
        self._scene = scene
        self._camera_fov = camera_fov
        self._paths: set = set()
        # path -> what it was last drawn from; unchanged nodes are not sent again
        self._drawn: dict = {}
        self._map_shown = None
        self._map_nodes: set = set()  # what draw_map last put up
        self._views_for = None
        self._views: list = []
        self._gizmos: dict = {}
        self._handle_shown: dict = {}  # map index -> whether its handle shows

        scene.set_up_direction("+y")
        scene.add_frame("/origin", axes_length=1.0, axes_radius=0.01)
        scene.add_grid(
            "/floor",
            width=GRID_SIZE,
            height=GRID_SIZE,
            plane=GRID_PLANE,
            cell_size=GRID_CELL,
            cell_color=GRID_CELL_COLOR,
            section_size=GRID_SECTION,
            section_color=GRID_SECTION_COLOR,
        )

    def gizmo(self, index: int = 0):
        """The handle that moves this map, made once: rebuilt, it would snap back mid-drag."""
        if index not in self._gizmos:
            self._gizmos[index] = self._scene.add_transform_controls(
                map_path(index),
                scale=GIZMO_SCALE,
                disable_axes=True,
                disable_sliders=True,
                disable_rotations=True,
            )
            self._handle_shown[index] = False
        return self._gizmos[index]

    def show_handle(self, shown: bool, index: int = 0):
        """Offer the handle or not. Disabled, not hidden: hiding would hide the parked cameras."""
        handle = self.gizmo(index)
        if self._handle_shown[index] == shown:
            return  # each of these is a message to every browser

        handle.disable_axes = not shown
        handle.disable_sliders = not shown
        handle.disable_rotations = not shown
        self._handle_shown[index] = shown

    def set_transform(self, transform, index: int = 0):
        """Put the handle where the project left it, only if that moves it."""
        handle = self.gizmo(index)

        if tuple(handle.position) != transform.position:
            handle.position = transform.position
        if tuple(handle.wxyz) != transform.wxyz:
            handle.wxyz = transform.wxyz

    def on_transform(self, callback, index: int = 0):
        self.gizmo(index).on_update(lambda event: callback(event.target))

    def clear(self):
        """Forget the map, and the way anyone had turned it."""
        self.render([])
        for gizmo in self._gizmos.values():
            gizmo.remove()
        self._gizmos = {}
        self._handle_shown = {}
        self._paths = set()
        self._drawn = {}

    def _put(self, path: str, key, draw) -> None:
        """Draw this node, unless it was last drawn from the same thing."""
        if self._drawn.get(path) != key:
            draw()
            self._drawn[path] = key

    def render(self, leds: list[LED3D], unplaced=(), seen=None, map_index: int = 0):
        """Draw the map. `seen` is what each scan saw, by view id."""
        wanted: set = set()
        seen = seen or {}
        root = map_path(map_index)
        self.show_handle(bool(leds), map_index)

        if self._views_for is not leds:
            self._views_for, self._views = leds, get_all_views(leds)

        for view in self._views:
            path = f"{root}/views/{view.view_id}"
            scan = seen.get(view.view_id)
            key = (
                "placed",
                tuple(map(float, view.position)),
                tuple(map(float, view.rotation)),
                (len(scan.detections), scan.label) if scan else None,
            )
            self._put(
                path,
                key,
                lambda path=path, view=view, scan=scan: self._scene.add_camera_frustum(
                    path,
                    fov=np.deg2rad(self._camera_fov),
                    aspect=1.0,  # the reconstruction camera model is square
                    scale=FRUSTUM_SCALE,
                    color=LED_COLOR_GREY,
                    image=(
                        detection_image(scan.detections, scan.label) if scan else None
                    ),
                    wxyz=view.rotation,
                    position=view.position,
                ),
            )
            wanted.add(path)

        spacing = row_spacing(self._camera_fov)
        for index, view in enumerate(unplaced):
            path = f"{root}/unplaced/{view.view_id}"
            key = ("unplaced", index, view.failed, len(view.detections), view.label)
            self._put(
                path,
                key,
                lambda path=path, index=index, view=view: self._scene.add_camera_frustum(
                    path,
                    fov=np.deg2rad(self._camera_fov),
                    aspect=1.0,
                    scale=FRUSTUM_SCALE,
                    color=UNPLACEABLE_COLOR if view.failed else LED_COLOR_GREY,
                    image=detection_image(view.detections, view.label),
                    wxyz=ROW_ROTATION,
                    position=row_position(index, spacing),
                ),
            )
            wanted.add(path)

        if leds:
            # a reconstruction is a new list each time, so its id says whether the map
            # changed; held, so the id cannot be reused
            self._map_shown = leds
            self._put(f"{root}/map", id(leds), lambda: self.draw_map(leds, root))
            wanted.update(self._map_nodes)

        for path in self._paths - wanted:
            self._scene.remove_by_name(path)
            self._drawn.pop(path, None)
        if not leds:
            self._drawn.pop(f"{root}/map", None)

        self._paths = wanted

    def draw_map(self, leds: list, root: str) -> None:
        positions = np.array([led.point.position for led in leds])

        self._scene.add_point_cloud(
            f"{root}/leds",
            points=positions,
            colors=np.array([led.get_color() for led in leds]),
            point_size=POINT_SIZE,
        )

        normals = np.array([led.point.normal for led in leds]) * NORMAL_LENGTH
        self._scene.add_line_segments(
            f"{root}/normals",
            points=np.stack([positions, positions + normals], axis=1),
            colors=(255, 255, 255),
        )

        self._map_nodes = {f"{root}/leds", f"{root}/normals"}
        segments = strip_segments(leds)
        if len(segments):
            self._scene.add_line_segments(
                f"{root}/strips",
                points=positions[segments],
                colors=LED_COLOR_GREY,
            )
            self._map_nodes.add(f"{root}/strips")
