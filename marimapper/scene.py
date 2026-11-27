"""Draws an LED map into a viser scene, reconstructed or not.

A map and the cameras it placed hang under one node with a gizmo, so
dragging moves them together. Scans with no camera pose park along the grid's
far edge, and scans turned off along its left; both hang outside the gizmo,
so moving the map leaves them where they are. Each camera's colour says whether
it was placed, and it shows what it saw as dots on its image plane, each in
its LED's colour, with its name on the camera. The colours are palette's.
"""

from dataclasses import dataclass, field

import numpy as np
import viser
import viser.transforms

from marimapper import palette
from marimapper.led import LED3D, get_all_views, get_distance
from marimapper.projection import ALONG_X, ALONG_Y, ALONG_Z, flattened_axis

LED_COLOR_GREY = (204, 204, 204)
NORMAL_LENGTH = 0.2
POINT_SIZE = 0.05
# units: neighbouring LEDs sit 1.0 apart after rescaling
FRUSTUM_SCALE = 1.8

# in camera widths: two leaves one camera of space between each
ROW_CAMERAS_APART = 2.0
# a half turn about the RIGHT axis: about up would hang the image upside down
ROW_ROTATION = (0.0, 1.0, 0.0, 0.0)

# a half turn about the RIGHT axis, then a quarter turn about up: facing +x
# from the grid's left edge, image the right way up
SIDE_ROTATION = (0.0, float(np.sqrt(0.5)), 0.0, float(np.sqrt(0.5)))

PLACED_COLOR = palette.CAMERA_PLACED
UNPLACEABLE_COLOR = palette.CAMERA_UNPLACEABLE
POOR_OVERLAP_COLOR = palette.CAMERA_POOR_OVERLAP
DISABLED_COLOR = palette.CAMERA_DISABLED

# outside the map's handle, so moving the map leaves them be
PARKED_ROOT = "/parked"

DOT_COLOR = palette.YELLOW  # seen by one camera, not reconstructed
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

# the map flattened onto the floor or a wall: seen along y, z or x,
# whichever is chosen. In the world, not under the map's handle: a shadow
# stays on its wall while the map is dragged, and follows it there.
SHADOW_ROOT = "/shadows"
# each wall, the floor too, stands this far from the map's nearest LED, in
# LED spacings, with a grid of its own as big as the shadow: never the floor
# grid's, which a big map or one dragged away from the origin overhangs
SHADOW_MARGIN = 5.0
# a shadow's LEDs in their own colours, this bright: dots lined up across the
# three views read as the same LED
SHADOW_BRIGHTNESS = 0.5
SHADOW_POINT_SIZE = POINT_SIZE * 0.8
SHADOW_STRIP_COLOR = (110, 110, 110)
SHADOW_GRID_CELL_COLOR = (45, 45, 45)
SHADOW_GRID_SECTION_COLOR = (70, 70, 70)
# viser fades a grid out 100 from the camera by default, which cut the far
# end off a big map's wall: far enough that nothing in reach fades
SHADOW_GRID_FADE = 10_000.0

X, Y, Z = 0, 1, 2
# view -> the wall its shadow falls on
WALLS = {ALONG_Y: "floor", ALONG_Z: "back", ALONG_X: "side"}


@dataclass
class UnplacedView:
    """What a scan saw, for its camera. overlap: how many of its LEDs another
    enabled camera saw too; active: it is the scan running now; disabled: it
    is turned off. dot_colors: one per detection, else all DOT_COLOR."""

    view_id: int
    detections: list = field(default_factory=list)  # (u, v), normalised
    overlap: int = 0
    label: str = ""
    active: bool = False
    disabled: bool = False
    dot_colors: object = None


def camera_color(view: UnplacedView, placed: bool = False) -> tuple:
    """The camera's outline: off, placed, or why it is not."""
    if view.disabled:
        return DISABLED_COLOR
    if placed:
        return PLACED_COLOR
    if view.overlap >= palette.GOOD_OVERLAP:
        return UNPLACEABLE_COLOR
    return POOR_OVERLAP_COLOR


def camera_thickness(view) -> float:
    """Bold for the scan running now."""
    if view is not None and view.active:
        return palette.ACTIVE_CAMERA_LINE
    return palette.CAMERA_LINE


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


def side_position(index: int, spacing: float) -> tuple:
    """Along the grid's left edge from its far corner, further out once full."""
    per_row = max(1, int(GRID_SIZE // spacing))
    column, row = index % per_row, index // per_row
    return (
        -ROW_DISTANCE - row * spacing,
        0.0,
        -GRID_SIZE / 2 + (column + 0.5) * spacing,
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


def world_positions(local: np.ndarray, position=None, wxyz=None) -> np.ndarray:
    """Where the map's handle puts these points: rotated, then moved."""
    points = np.asarray(local, dtype=float).reshape(-1, 3)
    if wxyz is not None:
        rotation = viser.transforms.SO3(np.asarray(wxyz, dtype=float)).as_matrix()
        points = points @ rotation.T
    if position is not None:
        points = points + np.asarray(position, dtype=float)
    return points


def shadow_levels(points: np.ndarray) -> dict:
    """wall -> where it stands along the axis it flattens.

    Below the map, behind it and to its left, from where a browser starts, so
    the map never hides them; each the same margin clear of it, wherever the
    map is dragged, so none jumps as it moves.
    """
    low = points.min(axis=0)
    return {
        "floor": low[Y] - SHADOW_MARGIN,
        "back": low[Z] - SHADOW_MARGIN,
        "side": low[X] - SHADOW_MARGIN,
    }


def flattened(points: np.ndarray, axis: int, level: float) -> np.ndarray:
    """The points pressed flat onto the plane where `axis` is `level`."""
    flat = np.array(points, dtype=float)
    flat[:, axis] = level
    return flat


def wall_grid(points: np.ndarray, levels: dict, wall: str):
    """(plane, width, height, centre) of a wall's grid: the shadow, a margin
    round it, and down to the floor and back to the other wall, so the three
    meet in a corner."""
    high = points.max(axis=0) + SHADOW_MARGIN
    floor, back, side = levels["floor"], levels["back"], levels["side"]

    if wall == "floor":
        return (
            "xz",
            high[X] - side,
            high[Z] - back,
            ((side + high[X]) / 2, floor, (back + high[Z]) / 2),
        )
    if wall == "back":
        return (
            "xy",
            high[X] - side,
            high[Y] - floor,
            ((side + high[X]) / 2, (floor + high[Y]) / 2, back),
        )
    return (
        "zy",
        high[Z] - back,
        high[Y] - floor,
        (side, (floor + high[Y]) / 2, (back + high[Z]) / 2),
    )


class SceneRenderer:

    def __init__(self, scene: viser.SceneApi, camera_fov: int = 60):
        self._scene = scene
        self._camera_fov = camera_fov
        self._paths: set = set()
        # path -> what it was last drawn from; unchanged nodes are not sent again
        self._drawn: dict = {}
        # path -> the frame a camera hangs in, moved rather than made again
        self._frames: dict = {}
        self._map_shown = None
        self._map_nodes: set = set()  # what draw_map last put up
        self._views_for = None
        self._views: list = []
        self._gizmos: dict = {}
        self._handle_shown: dict = {}  # map index -> whether its handle shows
        self._shadow_root = None  # where the shadow on show is drawn under
        self._shadows_held = None  # its map, so the id in its key cannot be reused
        self._shadow_nodes: set = set()  # its parts, to take down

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
        """Offer the handle or not. Disabled, not hidden: hiding it hides the map."""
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
        self.render_shadows([])
        for gizmo in self._gizmos.values():
            gizmo.remove()
        self._gizmos = {}
        self._handle_shown = {}
        self._paths = set()
        self._drawn = {}
        self._frames = {}

    def _put(self, path: str, key, draw) -> None:
        """Draw this node, unless it was last drawn from the same thing."""
        if self._drawn.get(path) != key:
            draw()
            self._drawn[path] = key

    def render(
        self,
        leds: list[LED3D],
        unplaced=(),
        seen=None,
        map_index: int = 0,
        disabled=(),
    ):
        """Draw the map and every scan's camera.

        `seen` is what each enabled scan saw, by view id: a placed camera
        missing from it is a scan turned off since the map was built, which
        `disabled` parks at the side instead.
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
            wanted |= self.put_camera(
                f"{root}/views/{view.view_id}",
                tuple(map(float, view.position)),
                tuple(map(float, view.rotation)),
                scan,
                camera_color(scan, placed=True) if scan is not None else PLACED_COLOR,
            )

        spacing = row_spacing(self._camera_fov)
        for index, view in enumerate(unplaced):
            wanted |= self.put_camera(
                f"{PARKED_ROOT}/unplaced/{view.view_id}",
                row_position(index, spacing),
                ROW_ROTATION,
                view,
                camera_color(view),
            )
        for index, view in enumerate(disabled):
            wanted |= self.put_camera(
                f"{PARKED_ROOT}/disabled/{view.view_id}",
                side_position(index, spacing),
                SIDE_ROTATION,
                view,
                DISABLED_COLOR,
            )

        if leds:
            # a reconstruction is a new list each time, so its id says whether the map
            # changed; held, so the id cannot be reused
            self._map_shown = leds
            self._put(f"{root}/map", id(leds), lambda: self.draw_map(leds, root))
            wanted.update(self._map_nodes)

        # a camera's dots and name before the camera, and it before its frame
        for path in sorted(self._paths - wanted, key=len, reverse=True):
            self._scene.remove_by_name(path)
            self._drawn.pop(path, None)
            self._frames.pop(path, None)
        if not leds:
            self._drawn.pop(f"{root}/map", None)

        self._paths = wanted

    def render_shadows(self, leds: list, transform=None, view: str = ALONG_Y) -> None:
        """The chosen view's shadow on its wall, as the handle has the map now.
        Nothing for any other view (none), or with no map.

        Sent through _put like everything else, under the wall's root: its key
        is the map and the handle.
        """
        root = key = None
        if leds and view in WALLS:
            moved = None if transform is None else (transform.position, transform.wxyz)
            root, key = f"{SHADOW_ROOT}/{WALLS[view]}", (id(leds), moved)

        if root != self._shadow_root:
            self.take_shadow_down()
        if root is None:
            return
        self._shadow_root, self._shadows_held = root, leds
        self._put(root, key, lambda: self.cast_shadow(leds, transform, view))

    def take_shadow_down(self) -> None:
        """Remove the shadow on show, and forget it was drawn."""
        for path in self._shadow_nodes:
            self._scene.remove_by_name(path)
        self._shadow_nodes = set()
        if self._shadow_root is not None:
            self._drawn.pop(self._shadow_root, None)
        self._shadow_root = None

    def cast_shadow(self, leds: list, transform, view: str) -> None:
        """Draw the shadow, and take down any part of the last one it lacks."""
        placed = [led for led in leds if led.has_position()]
        wanted = self.draw_shadow(placed, view, transform) if placed else set()

        for path in self._shadow_nodes - wanted:
            self._scene.remove_by_name(path)
        self._shadow_nodes = wanted

    def draw_shadow(self, leds: list, view: str, transform=None) -> set:
        """One view's dots, strips and wall grid. Returns their paths."""
        points = world_positions(
            [led.point.position for led in leds],
            None if transform is None else transform.position,
            None if transform is None else transform.wxyz,
        )
        colors = (
            np.array([led.get_color() for led in leds], dtype=float) * SHADOW_BRIGHTNESS
        ).astype(np.uint8)
        segments = strip_segments(leds)
        levels = shadow_levels(points)

        paths = set()
        wall = WALLS[view]
        root = f"{SHADOW_ROOT}/{wall}"
        flat = flattened(points, flattened_axis(view), levels[wall])

        self._scene.add_point_cloud(
            f"{root}/leds",
            points=flat,
            colors=colors,
            point_size=SHADOW_POINT_SIZE,
        )
        paths.add(f"{root}/leds")

        if len(segments):
            self._scene.add_line_segments(
                f"{root}/strips",
                points=flat[segments],
                colors=SHADOW_STRIP_COLOR,
            )
            paths.add(f"{root}/strips")

        plane, width, height, centre = wall_grid(points, levels, wall)
        self._scene.add_grid(
            f"{root}/grid",
            width=width,
            height=height,
            plane=plane,
            position=centre,
            cell_size=GRID_CELL,
            cell_color=SHADOW_GRID_CELL_COLOR,
            section_size=GRID_SECTION,
            section_color=SHADOW_GRID_SECTION_COLOR,
            shadow_opacity=0.0,
            fade_distance=SHADOW_GRID_FADE,
        )
        paths.add(f"{root}/grid")

        return paths

    def place(self, path: str, position, wxyz) -> None:
        """The frame a camera hangs in, made once and moved after.

        viser makes a node, then sends where it goes, so a camera made in its
        place showed at its parent's origin for a moment first. Made inside a
        frame that is already there, it appears where it belongs.
        """
        frame = self._frames.get(path)
        if frame is None:
            self._frames[path] = self._scene.add_frame(
                path, show_axes=False, position=position, wxyz=wxyz
            )
            return
        if not np.allclose(frame.position, position):
            frame.position = position
        if not np.allclose(frame.wxyz, wxyz):
            frame.wxyz = wxyz

    def put_camera(self, path: str, position, wxyz, scan, color) -> set:
        """A camera in its frame, with what its scan saw. Returns the paths."""
        self.place(path, position, wxyz)
        camera = f"{path}/camera"
        thickness = camera_thickness(scan)
        self._put(
            camera,
            ("camera", color, thickness),
            lambda: self._scene.add_camera_frustum(
                camera,
                fov=np.deg2rad(self._camera_fov),
                aspect=1.0,  # the reconstruction camera model is square
                scale=FRUSTUM_SCALE,
                color=color,
                thickness=thickness,
            ),
        )
        paths = {path, camera}
        if scan is not None:
            paths |= self.put_what_it_saw(path, scan)
        return paths

    def put_what_it_saw(self, frame: str, scan: UnplacedView) -> set:
        """The scan's detections as dots on its camera's image plane, and its
        name on the camera: in its frame, so they move with it. Returns their
        paths.
        """
        paths = set()

        if len(scan.detections):
            dots = f"{frame}/dots"
            colors = DOT_COLOR
            if scan.dot_colors is not None:
                colors = np.asarray(scan.dot_colors, dtype=np.uint8).reshape(-1, 3)
            shades = colors.tobytes() if isinstance(colors, np.ndarray) else colors
            self._put(
                dots,
                ("dots", len(scan.detections), scan.label, shades),
                lambda: self._scene.add_point_cloud(
                    dots,
                    points=dot_positions(scan.detections, self._camera_fov),
                    colors=colors,
                    point_size=DOT_SIZE,
                ),
            )
            paths.add(dots)

        if scan.label:
            name = f"{frame}/name"
            # at the camera, in its frame: viser's labels break given a position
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
