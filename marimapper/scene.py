"""Draws an LED map into a viser scene, reconstructed or not.

Scans with no camera pose park in a row along the grid's far edge. Each
camera shows what it saw as dots on its image plane, see-through so the map
shows behind, with its name on the camera. A map and its cameras hang under
one node with a gizmo, so dragging moves them together.
"""

from dataclasses import dataclass, field

import numpy as np
import viser

from marimapper.led import LED3D, get_all_views, get_distance

LED_COLOR_GREY = (204, 204, 204)
NORMAL_LENGTH = 0.2
POINT_SIZE = 0.05
# units: neighbouring LEDs sit 1.0 apart after rescaling
FRUSTUM_SCALE = 1.8

# in camera widths: two leaves one camera of space between each
ROW_CAMERAS_APART = 2.0
# a half turn about the RIGHT axis: about up would hang the image upside down
ROW_ROTATION = (0.0, 1.0, 0.0, 0.0)

UNPLACEABLE_COLOR = (255, 80, 80)

DOT_COLOR = (255, 165, 0)  # orange, as a detected-but-unreconstructed LED
# small: a strip's LEDs sit close together on the plane, and wider dots merge
DOT_SIZE = 0.03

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
# the row of unplaced cameras stands on the grid's edge, out of the map's way
ROW_DISTANCE = GRID_SIZE / 2

# where a browser's view starts: above and behind the parked row, the whole
# grid in sight at viser's 75 degree field of view
START_POSITION = (0.0, 26.0, 44.0)
START_LOOK_AT = (0.0, 0.0, 0.0)


@dataclass
class UnplacedView:
    """A scan with detections but no camera pose. failed: reconstruction left it out."""

    view_id: int
    detections: list = field(default_factory=list)  # (u, v), normalised
    failed: bool = False
    label: str = ""


def image_plane(camera_fov: int = 60) -> tuple:
    """(half width, half height, distance) of a square frustum's image plane.

    viser scales every frustum to the same volume before applying its scale,
    so this is not simply scale * tan(fov / 2).
    """
    half = np.tan(np.deg2rad(camera_fov) / 2)
    volume = np.cbrt(half * half / 3.0)
    return (
        FRUSTUM_SCALE * half / volume,
        FRUSTUM_SCALE * half / volume,
        FRUSTUM_SCALE / volume,
    )


def dot_positions(detections, camera_fov: int = 60) -> np.ndarray:
    """Each detection on the frustum's image plane, in the camera's own frame.

    (0, 0) is the picture's top left, as the camera saw it: +y is down.
    """
    if not len(detections):
        return np.empty((0, 3))

    half_width, half_height, distance = image_plane(camera_fov)
    uv = np.clip(np.asarray(detections, dtype=float), 0.0, 1.0)
    return np.column_stack(
        (
            (2 * uv[:, 0] - 1) * half_width,
            (2 * uv[:, 1] - 1) * half_height,
            np.full(len(uv), distance),
        )
    )


def map_path(index: int = 0) -> str:
    return f"{MAP_ROOT}/{index}"


def frustum_width(camera_fov: int = 60) -> float:
    return 2 * image_plane(camera_fov)[0]


def row_spacing(camera_fov: int = 60) -> float:
    return ROW_CAMERAS_APART * frustum_width(camera_fov)


def row_position(index: int, spacing: float) -> tuple:
    """Along the grid's far edge from its left corner, further back once full."""
    per_row = max(1, int(GRID_SIZE // spacing))
    column, row = index % per_row, index // per_row
    return (
        -GRID_SIZE / 2 + (column + 0.5) * spacing,
        0.0,
        ROW_DISTANCE + row * spacing,
    )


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
        """Draw the map. `seen` is what each scan saw, by view id: a placed
        camera missing from it belongs to a scan turned off, and is not drawn.
        """
        wanted: set = set()
        root = map_path(map_index)
        self.show_handle(bool(leds), map_index)

        if self._views_for is not leds:
            self._views_for, self._views = leds, get_all_views(leds)

        for view in self._views:
            scan = seen.get(view.view_id) if seen is not None else None
            if seen is not None and scan is None:
                continue  # turned off since this map was built
            path = f"{root}/views/{view.view_id}"
            pose = (
                tuple(map(float, view.position)),
                tuple(map(float, view.rotation)),
            )
            self._put(
                path,
                ("placed", pose),
                lambda path=path, view=view: self._scene.add_camera_frustum(
                    path,
                    fov=np.deg2rad(self._camera_fov),
                    aspect=1.0,  # the reconstruction camera model is square
                    scale=FRUSTUM_SCALE,
                    color=LED_COLOR_GREY,
                    wxyz=view.rotation,
                    position=view.position,
                ),
            )
            wanted.add(path)
            if scan is not None:
                wanted.update(self.put_what_it_saw(path, scan))

        spacing = row_spacing(self._camera_fov)
        for index, view in enumerate(unplaced):
            path = f"{root}/unplaced/{view.view_id}"
            self._put(
                path,
                ("unplaced", index, view.failed),
                lambda path=path, index=index, view=view: self._scene.add_camera_frustum(
                    path,
                    fov=np.deg2rad(self._camera_fov),
                    aspect=1.0,
                    scale=FRUSTUM_SCALE,
                    color=UNPLACEABLE_COLOR if view.failed else LED_COLOR_GREY,
                    wxyz=ROW_ROTATION,
                    position=row_position(index, spacing),
                ),
            )
            wanted.add(path)
            wanted.update(self.put_what_it_saw(path, view))

        if leds:
            # a reconstruction is a new list each time, so its id says whether the map
            # changed; held, so the id cannot be reused
            self._map_shown = leds
            self._put(f"{root}/map", id(leds), lambda: self.draw_map(leds, root))
            wanted.update(self._map_nodes)

        # a camera's dots and name before the camera
        for path in sorted(self._paths - wanted, key=len, reverse=True):
            self._scene.remove_by_name(path)
            self._drawn.pop(path, None)
        if not leds:
            self._drawn.pop(f"{root}/map", None)

        self._paths = wanted

    def put_what_it_saw(self, camera: str, scan: UnplacedView) -> set:
        """The scan's detections as dots on its camera's image plane, and its
        name on the camera: children, so they move with it. Returns their paths.
        """
        paths = set()

        if len(scan.detections):
            dots = f"{camera}/dots"
            self._put(
                dots,
                ("dots", len(scan.detections), scan.label),
                lambda: self._scene.add_point_cloud(
                    dots,
                    points=dot_positions(scan.detections, self._camera_fov),
                    colors=DOT_COLOR,
                    point_size=DOT_SIZE,
                ),
            )
            paths.add(dots)

        if scan.label:
            name = f"{camera}/name"
            # at the camera, its parent: viser's labels break given a position
            self._put(
                name,
                ("name", scan.label),
                lambda: self._scene.add_label(name, scan.label),
            )
            paths.add(name)

        return paths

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
