"""Draws an LED map into a viser scene, reconstructed or not.

A map and the cameras it placed hang under one node with a gizmo, so
dragging moves them together. Scans with no camera pose park along the grid's
far edge, and scans turned off along its left; both hang outside the gizmo,
so moving the map leaves them where they are. Each camera's colour says whether
it was placed, and it shows what it saw as dots on its image plane, each in
its LED's colour, with its name on the camera. The colours are palette's.
"""

from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
import viser
import viser.transforms

from marimapper import palette, tone
from marimapper.led import LedMap
from marimapper.utils import Same

LED_COLOR_GREY = (204, 204, 204)
# each LED is a round disk lying as the LED does: its face the LED's colour,
# its back and rim dimmed to BACK_SHADE of it. Only the faces towards the view
# are drawn, so an LED turned away from it shows dark. Small enough that
# neighbours never touch by default. Sizes are in scene units: after
# rescaling neighbouring LEDs sit 1.0 apart, so one is an LED spacing
LED_SIZE = 0.3  # across each LED's disk
LED_SIZES = (0.05, 1.2)
# a fifth of its width: edge on, still a sliver
LED_THICKNESS = 0.2
DISK_SIDES = 24
BACK_SHADE = 0.35
# a strip is a ribbon from each LED to the next, a third as wide as an LED: its
# face grey, its back dimmed the same. It runs the way the strip does and
# faces the way its LEDs do on average over this many either side: each LED
# faces the cameras that saw it, which differ from one to the next, and
# followed LED by LED the ribbon twisted
STRIP_SIZE = 0.1  # across each strip's ribbon
STRIP_SIZES = (0.05, 1.0)
STRIP_SMOOTHING = 3
# viser's meshes are lit, unlike its points and lines. Ambient light alone
# shades every face alike, so they show one colour flat, which tone.shown_as
# makes the colour asked for. No default lights and no environment map:
# those fetch a lighting image from the web, and the scene waits for it
AMBIENT_LIGHT = tone.AMBIENT_LIGHT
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

# the logo, lying on the floor under the origin. Faint by its own alpha:
# viser's images take no opacity
FLOOR_LOGO_FILE = Path(__file__).parent / "images" / "floor_logo.png"
FLOOR_LOGO_WIDTH = 24.0
FLOOR_LOGO_HEIGHT = FLOOR_LOGO_WIDTH / 2
# a quarter turn about x, the other way from lying face up: the image's top
# towards the near edge
FLOOR_LOGO_ROTATION = (float(np.sqrt(0.5)), float(np.sqrt(0.5)), 0.0, 0.0)


def floor_logo() -> np.ndarray:
    """The logo as RGBA, for viser: cv2 reads it BGRA."""
    return cv2.cvtColor(
        cv2.imread(str(FLOOR_LOGO_FILE), cv2.IMREAD_UNCHANGED), cv2.COLOR_BGRA2RGBA
    )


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


# what the View folder's sliders reach: (smallest, largest). Never 0: a
# camera scaled to nothing spaces the parked row by nothing, and divides by it
CAMERA_SCALES = (0.1, 3.0)
LABEL_SCALES = (0.25, 3.0)


def within(value: float, limits: tuple) -> float:
    """value, held to (smallest, largest)."""
    low, high = limits
    return min(max(float(value), low), high)


@dataclass(frozen=True)
class Shown:
    """Which parts of the scene are drawn: the Reconstruction tab's View folder.
    cameras covers every camera, placed or parked, with its dots and name."""

    cameras: bool = True
    camera_names: bool = True
    strips: bool = True
    floor_grid: bool = True  # and the origin's axes
    camera_scale: float = 1.0  # of each camera and its dots, not its name
    label_scale: float = 1.0  # of each camera's name, on screen
    led_size: float = LED_SIZE  # across each LED's disk, in scene units
    strip_size: float = STRIP_SIZE  # across each strip, in scene units

    def __post_init__(self):
        """A box typed into passes through 0 on its way to 0.1: held in range."""
        object.__setattr__(
            self, "camera_scale", within(self.camera_scale, CAMERA_SCALES)
        )
        object.__setattr__(self, "label_scale", within(self.label_scale, LABEL_SCALES))
        object.__setattr__(self, "led_size", within(self.led_size, LED_SIZES))
        object.__setattr__(self, "strip_size", within(self.strip_size, STRIP_SIZES))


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


def disk() -> tuple:
    """A disk of radius 1 facing +z, LED_THICKNESS thick to its radius: its
    face (vertices, faces), and its back and rim, each wound to face out."""
    half = LED_THICKNESS  # its radius is 1, so its width 2
    angles = np.linspace(0.0, 2 * np.pi, DISK_SIDES, endpoint=False)
    ring = np.column_stack([np.cos(angles), np.sin(angles), np.zeros(DISK_SIDES)])
    rim = np.arange(DISK_SIDES)
    after = (rim + 1) % DISK_SIDES

    face = np.vstack([[0.0, 0.0, half], ring + [0.0, 0.0, half]])
    face_faces = np.column_stack([np.zeros(DISK_SIDES), rim + 1, after + 1])

    # the back's centre, its ring, then the face's ring for the rim
    back = np.vstack([[0.0, 0.0, -half], ring - [0.0, 0.0, half], ring + [0, 0, half]])
    low, high = rim + 1, rim + 1 + DISK_SIDES
    low_after, high_after = after + 1, after + 1 + DISK_SIDES
    back_faces = np.vstack(
        [
            np.column_stack([np.zeros(DISK_SIDES), low_after, low]),
            np.column_stack([low, low_after, high_after]),
            np.column_stack([low, high_after, high]),
        ]
    )
    return (face, face_faces.astype(np.int32)), (back, back_faces.astype(np.int32))


def led_rotations(leds: LedMap) -> np.ndarray:
    """(n, 4) wxyz turning each LED's disk as the LED lies. One with no
    orientation worked out faces +z."""
    turned = leds.orientations.copy()
    turned[~turned.any(axis=(1, 2))] = np.eye(3)
    return viser.transforms.SO3.from_matrix(turned).wxyz


def dimmed(colors) -> np.ndarray:
    """These colours at BACK_SHADE: what an LED or strip turned away shows."""
    return np.round(np.asarray(colors, dtype=float) * BACK_SHADE).astype(np.uint8)


def _unit_rows(vectors: np.ndarray) -> np.ndarray:
    lengths = np.linalg.norm(vectors, axis=1, keepdims=True)
    return np.divide(vectors, lengths, out=np.zeros_like(vectors), where=lengths > 1e-9)


def strip_facing(leds: LedMap, segments: np.ndarray) -> np.ndarray:
    """(n, 3): which way the strip faces at each row, its LEDs' facing
    averaged over STRIP_SMOOTHING either side along the strip. Zero for a row
    whose LEDs have no facing worked out."""
    count = len(leds)
    joined = np.zeros(count, dtype=bool)  # row r is joined to row r + 1
    joined[segments[:, 0]] = True
    rows = np.arange(count)
    # each row's run of strip: its first and last row
    starts = np.maximum.accumulate(np.where(np.r_[True, ~joined[:-1]], rows, 0))
    ends = np.minimum.accumulate(np.where(~joined, rows, count - 1)[::-1])[::-1]

    summed = np.vstack([np.zeros(3), np.cumsum(leds.orientations[:, :, 2], axis=0)])
    low = np.maximum(rows - STRIP_SMOOTHING, starts)
    high = np.minimum(rows + STRIP_SMOOTHING, ends)
    return _unit_rows(summed[high + 1] - summed[low])


def ribbon(
    leds: LedMap, segments: np.ndarray, width: float, inset: float = 0.0
) -> tuple:
    """(vertices, faces) of a ribbon this wide along each segment: a flat
    strip of it square to the segment, facing as strip_facing says at its
    ends, and wound to face that way. Square to each segment, not to the
    strip at each LED: there, a sharp bend turned it edge on to the segment
    and pinched it to a point. Each stops inset short of the LED at either
    end, the radius of its disk: it faces as the strip does on average, not
    as that LED does, and ran on through the disk's face. Where nothing says
    which way it faces, it lies flat."""
    first, second = segments[:, 0], segments[:, 1]
    positions = leds.positions
    gaps = positions[second] - positions[first]
    runs = _unit_rows(gaps)
    # LEDs closer than two disks: the disks cover it all, so none is left
    short = np.minimum(inset, np.linalg.norm(gaps, axis=1) / 2)[:, None] * runs
    starts, ends = positions[first] + short, positions[second] - short
    facing = strip_facing(leds, segments)
    # across it, which makes its face, from the start to the end, look that way
    across = _unit_rows(np.cross(facing[first] + facing[second], runs))
    flat = ~across.any(axis=1)
    sideways = np.cross(runs[flat], [0.0, 1.0, 0.0])
    sideways[np.linalg.norm(sideways, axis=1) < 1e-9] = [1.0, 0.0, 0.0]  # straight up
    across[flat] = _unit_rows(sideways)

    half = across * width / 2
    corners = np.stack([starts - half, ends - half, ends + half, starts + half], axis=1)
    base = 4 * np.arange(len(segments))[:, None]
    faces = np.vstack([base + [0, 1, 2], base + [0, 2, 3]])
    return corners.reshape(-1, 3), faces.astype(np.int32)


DISK = disk()


def strip_segments(led_map: LedMap) -> np.ndarray:
    """Row pairs joining each LED to the next on the strip, where they are
    close enough to be a run of strip rather than a jump across the model."""
    rows = led_map.strip_pairs
    return np.column_stack((rows, rows + 1)).astype(int)


class SceneRenderer:
    def __init__(self, scene: viser.SceneApi, camera_fov: int = 60):
        self._scene = scene
        self._camera_fov = camera_fov
        self._paths: set = set()
        # path -> what it was last drawn from; unchanged nodes are not sent again
        self._drawn: dict = {}
        # path -> the frame a camera hangs in, moved rather than made again
        self._frames: dict = {}
        self._map_nodes: set = set()  # what draw_map last put up
        self._gizmos: dict = {}
        self._handle_shown: dict = {}  # map index -> whether its handle shows
        self._camera_scale = 1.0  # what each camera and its dots are scaled by
        self._label_scale = 1.0
        self._names_shown = True  # whether cameras carry their scan's name

        scene.set_up_direction("+y")
        scene.configure_default_lights(False)
        scene.configure_environment_map(None)
        scene.add_light_ambient("/ambient", intensity=AMBIENT_LIGHT)
        self._floor_shown = True
        self._origin = scene.add_frame("/origin", axes_length=1.0, axes_radius=0.01)
        self._floor = scene.add_grid(
            "/floor",
            width=GRID_SIZE,
            height=GRID_SIZE,
            plane=GRID_PLANE,
            cell_size=GRID_CELL,
            cell_color=GRID_CELL_COLOR,
            section_size=GRID_SECTION,
            section_color=GRID_SECTION_COLOR,
        )
        self._logo = scene.add_image(
            "/floor_logo",
            floor_logo(),
            render_width=FLOOR_LOGO_WIDTH,
            render_height=FLOOR_LOGO_HEIGHT,
            format="png",
            cast_shadow=False,
            receive_shadow=False,
            wxyz=FLOOR_LOGO_ROTATION,
            position=(0, 0, 0),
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
        self.render(LedMap.empty())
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
        leds: LedMap,
        unplaced=(),
        seen=None,
        map_index: int = 0,
        disabled=(),
        shown: Shown = Shown(),
    ):
        """Draw the map and every scan's camera, as far as `shown` says.

        `seen` is what each enabled scan saw, by view id: a placed camera
        missing from it is a scan turned off since the map was built, which
        `disabled` parks at the side instead.
        """
        wanted: set = set()
        root = map_path(map_index)
        self.show_handle(bool(len(leds)), map_index)
        self.show_floor(shown.floor_grid)
        self._names_shown = shown.camera_names
        self._camera_scale = shown.camera_scale
        self._label_scale = shown.label_scale

        if not shown.cameras:  # none of them, placed or parked
            leds_cameras, unplaced, disabled = (), (), ()
        else:
            leds_cameras = leds.cameras.values()

        for view in leds_cameras:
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

        # bigger cameras, further apart, so they don't overlap
        spacing = row_spacing(self._camera_fov) * shown.camera_scale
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

        if len(leds):
            # a reconstruction is a new list each time: which list says if it changed
            self._put(
                f"{root}/map",
                (Same(leds), shown.strips, shown.led_size, shown.strip_size),
                lambda: self.draw_map(leds, root, shown),
            )
            wanted.update(self._map_nodes)

        # a camera's dots and name before the camera, and it before its frame
        for path in sorted(self._paths - wanted, key=len, reverse=True):
            self._scene.remove_by_name(path)
            self._drawn.pop(path, None)
            self._frames.pop(path, None)
        if not len(leds):
            self._drawn.pop(f"{root}/map", None)

        self._paths = wanted

    def show_floor(self, shown: bool) -> None:
        """The grid, the origin's axes and the logo, hidden rather than removed."""
        if self._floor_shown == shown:
            return  # each of these is a message to every browser
        self._floor.visible = shown
        self._origin.visible = shown
        self._logo.visible = shown
        self._floor_shown = shown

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
        # sized here, not by its frame: viser scales a frame's axes, not its children
        scale = self._camera_scale
        self._put(
            camera,
            ("camera", color, thickness, scale),
            lambda: self._scene.add_camera_frustum(
                camera,
                fov=np.deg2rad(self._camera_fov),
                aspect=1.0,  # the reconstruction camera model is square
                scale=FRUSTUM_SCALE * scale,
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
                ("dots", len(scan.detections), scan.label, shades, self._camera_scale),
                lambda: self._scene.add_point_cloud(
                    dots,
                    # on the image plane of a frustum this much bigger
                    points=dot_positions(scan.detections, self._camera_fov)
                    * self._camera_scale,
                    colors=colors,
                    point_size=DOT_SIZE,
                ),
            )
            paths.add(dots)

        if scan.label and self._names_shown:
            name = f"{frame}/name"
            # at the camera, in its frame: viser's labels break given a position
            self._put(
                name,
                ("name", scan.label, self._label_scale),
                lambda: self._scene.add_label(
                    name, scan.label, font_screen_scale=self._label_scale
                ),
            )
            paths.add(name)

        return paths

    def draw_map(self, leds: LedMap, root: str, shown: Shown = Shown()) -> None:
        """The LEDs, and their strips if shown. A part left out is not in
        _map_nodes, so render takes it down."""
        positions = leds.positions
        rotations = led_rotations(leds)
        size = shown.led_size / 2  # the disk's radius
        colors = leds.colors()
        for side, (vertices, faces), shade in zip(
            ("leds", "led-backs"),
            DISK,
            (tone.shown_as(colors), tone.shown_as(dimmed(colors))),
            strict=True,
        ):
            self._scene.add_batched_meshes_simple(
                f"{root}/{side}",
                vertices=vertices * size,
                faces=faces,
                batched_wxyzs=rotations,
                batched_positions=positions,
                batched_colors=shade,
                lod="off",  # each is a handful of faces: nothing to simplify
                side="front",
                cast_shadow=False,
                receive_shadow=False,
            )
        self._map_nodes = {f"{root}/leds", f"{root}/led-backs"}

        segments = strip_segments(leds) if shown.strips else ()
        if len(segments):
            vertices, faces = ribbon(leds, segments, shown.strip_size, inset=size)
            for side, wound, shade in (
                ("strips", faces, LED_COLOR_GREY),
                ("strip-backs", faces[:, ::-1], dimmed(LED_COLOR_GREY)),
            ):
                # one of it, batched so its colour is sent as the LEDs' are
                self._scene.add_batched_meshes_simple(
                    f"{root}/{side}",
                    vertices=vertices,
                    faces=wound,
                    batched_wxyzs=np.array([[1.0, 0.0, 0.0, 0.0]]),
                    batched_positions=np.zeros((1, 3)),
                    batched_colors=tone.shown_as(shade),
                    lod="off",
                    side="front",
                    cast_shadow=False,
                    receive_shadow=False,
                )
                self._map_nodes.add(f"{root}/{side}")
