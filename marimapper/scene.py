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
import trimesh
import viser
import viser.transforms

from marimapper import mvr, palette
from marimapper.gdtf import Shape
from marimapper.led import LedMap
from marimapper.utils import Same

LED_COLOR_GREY = (204, 204, 204)
NORMAL_LENGTH = 0.2
# each LED is a low-poly sphere: an icosahedron split once, 80 faces, which
# reads as round at any distance a map is looked at from. Small enough that
# neighbours never touch, even at the LED scale slider's top
LED_RADIUS = 0.15
LED_SPHERE = trimesh.creation.icosphere(subdivisions=1, radius=1.0)
MM_PER_METRE = 1000.0
# the light is the same from every side, so a 3D model would show as a flat
# outline: each face is darkened by how far it turns from this, in its
# fixture's axes, to one of SHADES
LIT_FROM = np.array((0.36, -0.48, -0.8))
SHADES = (1.0, 0.82, 0.64, 0.46)
# round each LED picked out: this many times as wide as its sphere, or a
# fixture's own shape grown by this share of its longest side, or by this much
# of a map unit if that's more: a pixel's chip is too small for a share to show
HALO = 1.6
SWELL = 0.03
LEAST_SWELL = 0.06
# held while clicking or dragging to pick LEDs out: without it both move the view
SELECT_KEY = "shift"
# viser's meshes are lit, unlike its points and lines. Ambient light alone
# shades every face alike, so the spheres show their palette colour flat;
# this bright is nearest the colour. No default lights and no environment
# map: those fetch a lighting image from the web, and the scene waits for it
AMBIENT_LIGHT = 1.8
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
LED_SCALES = (0.25, 4.0)
NORMAL_SCALES = (0.25, 4.0)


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
    normals: bool = True
    fixtures: bool = True  # an LED with a fixture as that, not as a sphere
    floor_grid: bool = True  # and the origin's axes
    camera_scale: float = 1.0  # of each camera and its dots, not its name
    label_scale: float = 1.0  # of each camera's name, on screen
    led_scale: float = 1.0  # of each LED in the map
    normal_scale: float = 1.0  # of each LED's normal line

    def __post_init__(self):
        """A box typed into passes through 0 on its way to 0.1: held in range."""
        object.__setattr__(
            self, "camera_scale", within(self.camera_scale, CAMERA_SCALES)
        )
        object.__setattr__(self, "label_scale", within(self.label_scale, LABEL_SCALES))
        object.__setattr__(self, "led_scale", within(self.led_scale, LED_SCALES))
        object.__setattr__(
            self, "normal_scale", within(self.normal_scale, NORMAL_SCALES)
        )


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


def strip_segments(led_map: LedMap) -> np.ndarray:
    """Row pairs joining each LED to the next on the strip, where they are
    close enough to be a run of strip rather than a jump across the model."""
    rows = led_map.strip_pairs
    return np.column_stack((rows, rows + 1)).astype(int)


@dataclass(frozen=True, eq=False)
class Model:
    """What some LEDs are drawn as, in place of a sphere."""

    shape: Shape
    led_ids: frozenset


def rows_of(leds: LedMap, led_ids) -> np.ndarray:
    """The map's rows for these LEDs, those it has."""
    return np.flatnonzero(np.isin(leds.ids, np.fromiter(led_ids, dtype=np.int64)))


def shaded(shape: Shape) -> list:
    """(brightness, vertices, faces) for the faces of each shade: instances
    take one colour each, so each shade is a mesh of its own."""
    corners = shape.vertices[shape.faces]
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    lengths = np.linalg.norm(normals, axis=1)
    # 1 facing it, 0 facing away; a face of no size is neither
    facing_it = np.full(len(normals), 0.5)
    sized = lengths > 0
    facing_it[sized] = (normals[sized] @ LIT_FROM / lengths[sized] + 1) / 2
    which = np.minimum((1 - facing_it) * len(SHADES), len(SHADES) - 1).astype(int)

    parts = []
    for index, brightness in enumerate(SHADES):
        faces = shape.faces[which == index]
        if len(faces):
            used, renumbered = np.unique(faces, return_inverse=True)
            parts.append((brightness, shape.vertices[used], renumbered.reshape(-1, 3)))
    return parts


def swollen(shape: Shape) -> np.ndarray:
    """Its vertices in map units, each moved out of the surface enough to see."""
    # one normal a corner, not one a face: corners that met still do
    _, which = np.unique(shape.vertices.round(6), axis=0, return_inverse=True)
    which = which.reshape(-1)
    corners = shape.vertices[shape.faces]
    # as long as twice the face's area, so the big faces count for most.
    # trimesh's own vertex_normals wants scipy, and takes seconds without it
    facing = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    normals = np.zeros((which.max() + 1, 3))
    for corner in range(3):
        np.add.at(normals, which[shape.faces[:, corner]], facing)
    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    normals = np.divide(normals, lengths, out=normals, where=lengths > 0)
    vertices = shape.vertices * MM_PER_METRE / mvr.MM_PER_UNIT
    reach = max(np.ptp(vertices, axis=0).max() * SWELL, LEAST_SWELL)
    return vertices + normals[which] * reach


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
        self._halos: set = set()  # and what draw_selected did
        self._gizmos: dict = {}
        self._handle_shown: dict = {}  # map index -> whether its handle shows
        self._camera_scale = 1.0  # what each camera and its dots are scaled by
        self._label_scale = 1.0
        self._names_shown = True  # whether cameras carry their scan's name
        self._led_clicked = None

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

    def on_led_click(self, callback) -> None:
        """callback(led id) on a Shift+click, for maps drawn from now on. On
        viser's thread, so it should only queue something."""
        self._led_clicked = callback

    def on_box(self, callback) -> None:
        """callback(event) when a box is dragged with Shift held."""
        self._scene.on_rect_select(modifier=SELECT_KEY)(callback)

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
        models=(),
        selected=(),
    ):
        """Draw the map and every scan's camera, as far as `shown` says.

        `models`: what to draw some LEDs as, not spheres. `selected`: the ids
        of the LEDs picked out.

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
                (
                    Same(leds),
                    Same(models),
                    shown.strips,
                    shown.normals,
                    shown.fixtures,
                    shown.led_scale,
                    shown.normal_scale,
                ),
                lambda: self.draw_map(leds, root, shown, models),
            )
            wanted.update(self._map_nodes)

            rows = rows_of(leds, selected)
            if len(rows):

                def draw_selected():
                    self._halos = self.draw_selected(leds, rows, root, models, shown)

                self._put(
                    f"{root}/selected",
                    (
                        Same(leds),
                        Same(models),
                        rows.tobytes(),
                        shown.fixtures,
                        shown.led_scale,
                    ),
                    draw_selected,
                )
                wanted |= self._halos
            else:  # so the same ones picked again are drawn again
                self._drawn.pop(f"{root}/selected", None)

        # a camera's dots and name before the camera, and it before its frame
        for path in sorted(self._paths - wanted, key=len, reverse=True):
            self._scene.remove_by_name(path)
            self._drawn.pop(path, None)
            self._frames.pop(path, None)
        if not len(leds):
            self._drawn.pop(f"{root}/map", None)
            self._drawn.pop(f"{root}/selected", None)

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

    def draw_model(self, leds: LedMap, rows, model: Model, path: str) -> set:
        """These rows' LEDs as their fixture: true to size at the export's mm
        a unit and turned as the file turns them, in the colour their spheres
        would be. Returns the paths."""
        turned = mvr.fixture_orientations(leds)[rows]
        colors = leds.colors()[rows]
        paths = set()
        for index, (brightness, vertices, faces) in enumerate(shaded(model.shape)):
            shade = f"{path}-{index}"
            handle = self._scene.add_batched_meshes_simple(
                shade,
                vertices=vertices * MM_PER_METRE / mvr.MM_PER_UNIT,
                faces=faces,
                batched_wxyzs=viser.transforms.SO3.from_matrix(turned).wxyz,
                batched_positions=leds.positions[rows],
                batched_colors=np.round(colors * brightness).astype(np.uint8),
                lod="off",
                cast_shadow=False,
                receive_shadow=False,
            )
            self.clickable(handle, leds.ids[rows])
            paths.add(shade)
        return paths

    def clickable(self, handle, led_ids) -> None:
        """Shift+click on one of these, drawn one per LED, says which LED."""
        if self._led_clicked is None:
            return
        ids, clicked = led_ids.copy(), self._led_clicked

        @handle.on_click(modifier=SELECT_KEY)
        def _(event):
            if event.instance_index is not None:
                clicked(int(ids[event.instance_index]))

    def draw_selected(self, leds: LedMap, rows, root: str, models, shown) -> set:
        """A halo round each of these rows' LEDs: a wider sphere round a sphere,
        and a fixture a little swollen round itself. Returns the paths."""
        halos = []
        spheres = np.ones(len(leds), dtype=bool)
        for model in models if shown.fixtures else ():
            its_rows = rows_of(leds, model.led_ids)
            spheres[its_rows] = False
            halos.append(
                (
                    np.intersect1d(rows, its_rows),
                    swollen(model.shape),
                    model.shape.faces,
                )
            )
        halos.append(
            (
                rows[spheres[rows]],
                LED_SPHERE.vertices * (LED_RADIUS * shown.led_scale * HALO),
                LED_SPHERE.faces,
            )
        )

        turned = viser.transforms.SO3.from_matrix(mvr.fixture_orientations(leds)).wxyz
        paths = set()
        for index, (its_rows, vertices, faces) in enumerate(halos):
            if not len(its_rows):
                continue
            path = f"{root}/selected-{index}"
            self._scene.add_batched_meshes_simple(
                path,
                vertices=vertices,
                faces=faces,
                batched_wxyzs=turned[its_rows],
                batched_positions=leds.positions[its_rows],
                batched_colors=palette.SELECTED,
                # only its far side, so the LED shows inside it. Solid: the floor
                # and its logo would hide a see-through one that is below them
                side="back",
                lod="off",
                cast_shadow=False,
                receive_shadow=False,
            )
            paths.add(path)
        return paths

    def draw_map(
        self, leds: LedMap, root: str, shown: Shown = Shown(), models=()
    ) -> None:
        """The LEDs, each as its fixture or else a sphere, and their normals
        and strips if shown. A part left out is not in _map_nodes, so render
        takes it down."""
        positions = leds.positions
        self._map_nodes = set()

        spheres = np.ones(len(leds), dtype=bool)
        for index, model in enumerate(models if shown.fixtures else ()):
            rows = rows_of(leds, model.led_ids)
            if len(rows):
                self._map_nodes |= self.draw_model(
                    leds, rows, model, f"{root}/fixture-{index}"
                )
                spheres[rows] = False

        if spheres.any():
            handle = self._scene.add_batched_meshes_simple(
                f"{root}/leds",
                vertices=LED_SPHERE.vertices * (LED_RADIUS * shown.led_scale),
                faces=LED_SPHERE.faces,
                batched_wxyzs=np.tile((1.0, 0.0, 0.0, 0.0), (int(spheres.sum()), 1)),
                batched_positions=positions[spheres],
                batched_colors=leds.colors()[spheres],
                lod="off",  # each is a handful of faces: nothing to simplify
                cast_shadow=False,
                receive_shadow=False,
            )
            self.clickable(handle, leds.ids[spheres])
            self._map_nodes.add(f"{root}/leds")

        if shown.normals:
            normals = leds.normals * NORMAL_LENGTH * shown.normal_scale
            self._scene.add_line_segments(
                f"{root}/normals",
                points=np.stack([positions, positions + normals], axis=1),
                colors=(255, 255, 255),
            )
            self._map_nodes.add(f"{root}/normals")

        segments = strip_segments(leds) if shown.strips else ()
        if len(segments):
            self._scene.add_line_segments(
                f"{root}/strips",
                points=positions[segments],
                colors=LED_COLOR_GREY,
            )
            self._map_nodes.add(f"{root}/strips")
