"""LEDs where the cameras saw them, and the map solved from them.

A detection is one LED in one camera's picture. A solved map is a `LedMap`:
arrays, one row per LED placed, ids ascending and unique, so the next LED up
the strip is the next row and the whole map moves, scales or draws at once.
"""

from dataclasses import dataclass, field, replace
from enum import Enum
from multiprocessing import get_logger

import numpy as np
import viser.transforms

from marimapper import palette

logger = get_logger()

# the highest LED id anything handles: ranges and strips hold one entry per
# id, so a bigger one is memory nobody has. The largest driver addresses 9,600.
MAX_LED_ID = 1_000_000

# neighbouring LEDs farther apart than this are a jump across the model, not a
# run of strip: a map is rescaled so they sit 1.0 apart. On a strip sparser than
# most of the map it is this many of that strip's own spacings
MAX_STRIP_DISTANCE = 1.50
# what it takes to say a strip is sparser, rather than its LEDs badly placed or
# its steps jumps: this many steps to one side, this share of them that long,
# and this share of those within this much of their median
MIN_STEPS_TO_JUDGE = 5
SPARSE_SHARE = 0.8
SPARSE_AGREEMENT = 0.25

# how a filled gap runs between its ends: a straight line, or a curve that
# leaves and arrives the way the strip does either side of it
STRAIGHT = "straight"
CURVED = "curved"
GAP_SHAPES = (STRAIGHT, CURVED)
# points along a curve, for measuring it and spacing its LEDs along it
CURVE_SAMPLES = 200
# halvings in the search for the handle that gives a curve its length
CURVE_SEARCH_STEPS = 40
# a strip arriving and leaving within this of its gap's chord is not bent to
# the strip's length: jitter makes a straight strip's spacing look a touch
# long, and a curve taking up that slack would bulge. It follows an arc instead
NEARLY_STRAIGHT_DEG = 10.0
# cameras within this of straight along a strip don't say which side of it they
# are on: an LED's position is out by enough to decide it
END_ON_DEG = 5.0


@dataclass(frozen=True)
class View:
    """Where one scan's camera was placed: rotation is wxyz, as viser wants."""

    view_id: int
    position: np.ndarray = field(default_factory=lambda: np.zeros(3))
    rotation: tuple = (1.0, 0.0, 0.0, 0.0)
    # how far its LEDs land from where it saw them, once the map is solved:
    # root mean square, as a share of the frame's width. None: not measured
    error: float | None = None

    def moved(self, position) -> "View":
        return replace(self, position=np.asarray(position, dtype=float))


@dataclass(frozen=True)
class Detection:
    """One LED where one scan saw it: u and v are shares of the frame's width,
    from its top left, so v runs down the picture."""

    led_id: int
    u: float
    v: float


@dataclass(frozen=True)
class LED2D:
    """A detection with the scan it belongs to: what colmap is handed."""

    led_id: int
    view_id: int
    u: float
    v: float


def get_view_ids(leds: list[LED2D]) -> set[int]:
    return {led.view_id for led in leds}


class LEDInfo(Enum):
    NONE: int = 0

    RECONSTRUCTED: int = 1
    INTERPOLATED: int = 2
    MERGED: int = 3

    DETECTED: int = 4
    UNRECONSTRUCTABLE: int = 5


# what each kind of LED is drawn in, wherever it is drawn: see palette
INFO_COLORS = {
    LEDInfo.NONE: palette.GREY,
    LEDInfo.RECONSTRUCTED: palette.GREEN,
    LEDInfo.INTERPOLATED: palette.BLUE,
    # placed twice from cameras that disagreed: measured, unlike a gap filled,
    # but worth a second look
    LEDInfo.MERGED: palette.RED,
    LEDInfo.DETECTED: palette.YELLOW,
    LEDInfo.UNRECONSTRUCTABLE: palette.RED,
}

RECONSTRUCTED = LEDInfo.RECONSTRUCTED.value
INTERPOLATED = LEDInfo.INTERPOLATED.value
MERGED = LEDInfo.MERGED.value


def get_color(info: LEDInfo):
    return INFO_COLORS[info]


@dataclass(frozen=True, eq=False)
class LedMap:
    """A solved map. Never changed in place: each step makes a new one."""

    ids: np.ndarray  # (n,) LED ids, ascending, unique
    positions: np.ndarray  # (n, 3)
    # (n, 3, 3): which way each LED lies, its columns along the strip, across
    # it, and out of its face. Zero until worked out
    orientations: np.ndarray
    errors: np.ndarray  # (n,) colmap's reprojection error
    kinds: np.ndarray  # (n,) an LEDInfo value: reconstructed, interpolated, merged
    cameras: dict = field(default_factory=dict)  # view id -> View, each one placed
    seen_from: tuple = ()  # (n,) the view ids each LED was seen from

    @classmethod
    def empty(cls) -> "LedMap":
        return cls.of({})

    @classmethod
    def of(
        cls,
        positions: dict,
        cameras=(),
        seen_from: dict = None,
        kinds: dict = None,
        errors: dict = None,
        normals: dict = None,
    ) -> "LedMap":
        """A map from {led id: (x, y, z)}, one row per id: what a test or a
        driver's file reader has to hand. A normal given is all it has of
        which way an LED lies: see facing."""
        ids = sorted(positions)
        seen_from, kinds = seen_from or {}, kinds or {}
        errors, normals = errors or {}, normals or {}
        return cls(
            ids=np.array(ids, dtype=np.int64),
            positions=np.array([positions[i] for i in ids], dtype=float).reshape(-1, 3),
            orientations=np.array(
                [facing(normals.get(i, (0.0, 0.0, 0.0))) for i in ids], dtype=float
            ).reshape(-1, 3, 3),
            errors=np.array([errors.get(i, 0.0) for i in ids], dtype=float),
            kinds=np.array(
                [kinds.get(i, LEDInfo.RECONSTRUCTED).value for i in ids], dtype=np.int8
            ),
            cameras={view.view_id: view for view in cameras},
            seen_from=tuple(tuple(seen_from.get(i, ())) for i in ids),
        )

    def __len__(self) -> int:
        return len(self.ids)

    @property
    def normals(self) -> np.ndarray:
        """(n, 3): which way each LED faces. Zero until worked out."""
        return self.orientations[:, :, 2]

    def changed(self, **fields) -> "LedMap":
        return replace(self, **fields)

    def info(self) -> dict:
        """led id -> its LEDInfo."""
        return {
            int(led_id): LEDInfo(int(kind))
            for led_id, kind in zip(self.ids, self.kinds, strict=True)
        }

    def colors(self) -> np.ndarray:
        """Each row's colour as drawn, (n, 3)."""
        table = {kind.value: get_color(kind) for kind in LEDInfo}
        return np.array([table[int(kind)] for kind in self.kinds], dtype=np.uint8)

    def count(self, kind: LEDInfo) -> int:
        return int(np.count_nonzero(self.kinds == kind.value))

    def neighbours(self) -> np.ndarray:
        """Rows whose next row is the next LED on the strip: the first of each
        pair. The second is always the row after."""
        return np.flatnonzero(np.diff(self.ids) == 1)

    def spacing(self):
        """The median distance between neighbouring LEDs, or None when no two
        placed are neighbours (or all such sit on top of each other)."""
        rows = self.neighbours()
        steps = np.linalg.norm(self.positions[rows + 1] - self.positions[rows], axis=1)
        steps = steps[steps > 0]
        return float(np.median(steps)) if len(steps) else None


def merge_duplicates(ids, positions, errors, seen_from) -> tuple:
    """Rows sharing an LED id become one: colmap can place an LED twice from
    cameras that disagree. The one kept is the copy seen from the most views,
    the lower error breaking a tie: averaging put an LED halfway between it
    and a reflection a few views took for it. Every view that saw either is
    kept. Returns the columns of a map: ids, positions, errors, kinds and
    seen_from, ids ascending."""
    ids = np.asarray(ids, dtype=np.int64)
    positions = np.asarray(positions, dtype=float).reshape(-1, 3)
    errors = np.asarray(errors, dtype=float)
    unique, rows, counts = np.unique(ids, return_inverse=True, return_counts=True)

    # sorted by id, then most views first, then lowest error: each id's
    # first row is the copy to keep
    track_lengths = np.array([len(seen) for seen in seen_from], dtype=np.int64)
    order = np.lexsort((errors, -track_lengths, ids))
    starts = np.flatnonzero(np.diff(ids[order], prepend=-1))
    first = order[starts]
    merged_positions = positions[first]
    merged_errors = errors[first]

    merged_seen = [[] for _ in unique]
    for row, views in zip(rows, seen_from, strict=True):
        merged_seen[row].extend(views)

    kinds = np.where(counts > 1, MERGED, RECONSTRUCTED).astype(np.int8)
    if np.any(counts > 1):
        logger.debug(f"merged {len(ids) - len(unique)} leds")
    return (
        unique,
        merged_positions,
        merged_errors,
        kinds,
        tuple(tuple(views) for views in merged_seen),
    )


def rescale(led_map: LedMap, target_spacing: float = 1.0) -> LedMap:
    """Scale the map, cameras and all, so neighbouring LEDs sit
    target_spacing apart.

    With no two neighbours placed there is no spacing to go by, so the map
    keeps colmap's own scale: a median of nothing made every position NaN.
    """
    spacing = led_map.spacing()
    if spacing is None:
        logger.debug("no neighbouring LEDs placed, so the map keeps its scale")
        return led_map

    scale = target_spacing / spacing
    return led_map.changed(
        positions=led_map.positions * scale,
        cameras={
            view_id: view.moved(view.position * scale)
            for view_id, view in led_map.cameras.items()
        },
    )


def recenter(led_map: LedMap) -> LedMap:
    """Move the map, cameras and all, so its median LED is at the origin."""
    if not len(led_map):
        return led_map
    center = np.median(led_map.positions, axis=0)
    return led_map.changed(
        positions=led_map.positions - center,
        cameras={
            view_id: view.moved(view.position - center)
            for view_id, view in led_map.cameras.items()
        },
    )


# how far either side of an LED, in ids, its neighbours say how far apart
# LEDs are there
LOCAL_SPACING_REACH = 25


def local_spacing(led_map: LedMap, ids: np.ndarray) -> np.ndarray:
    """For each id, the median step between placed neighbours within
    LOCAL_SPACING_REACH ids of it; the whole map's spacing where none are,
    and 1 (what rescale makes it) where the map has no neighbours at all."""
    fallback = led_map.spacing() or 1.0
    rows = led_map.neighbours()
    steps = np.linalg.norm(
        led_map.positions[rows + 1] - led_map.positions[rows], axis=1
    )
    keep = steps > 0
    rows, steps = rows[keep], steps[keep]
    if not len(rows):
        return np.full(len(ids), fallback)

    # neighbour ids are ascending, so each window is one slice
    at = led_map.ids[rows]
    starts = np.searchsorted(at, ids - LOCAL_SPACING_REACH, side="left")
    ends = np.searchsorted(at, ids + LOCAL_SPACING_REACH, side="right")
    return np.array(
        [
            np.median(steps[start:end]) if end > start else fallback
            for start, end in zip(starts, ends, strict=True)
        ]
    )


def fill_gaps(
    led_map: LedMap,
    min_distance: float = 0.8,
    max_distance: float = 1.2,
    max_missing=5,
    shape: str = STRAIGHT,
) -> LedMap:
    """Place the LEDs missing between two placed ones, evenly along the line
    between them, or along a curve with a CURVED shape, where the gap is at
    most max_missing long and its ends are about as far apart as that many
    LEDs should be.

    How far apart LEDs should be is judged from the neighbours nearby, not
    the whole map: one install can mix strips of different densities (a
    tractor had LEDs four times closer on one run than the rest), and against
    the whole map's spacing the gaps on the minority strip never fit."""
    if len(led_map) < 2:
        return led_map

    gaps = np.diff(led_map.ids) - 1
    lengths = np.linalg.norm(np.diff(led_map.positions, axis=0), axis=1)
    per_led = lengths / (gaps + 1)
    candidates = np.flatnonzero((gaps >= 1) & (gaps <= max_missing))
    if not len(candidates):
        return led_map

    expected = local_spacing(led_map, led_map.ids[candidates])
    ratio = per_led[candidates] / expected
    fillable = candidates[(ratio > min_distance) & (ratio < max_distance)]
    if not len(fillable):
        return led_map

    if shape not in GAP_SHAPES:
        raise ValueError(f"no gap shape {shape!r}: {', '.join(GAP_SHAPES)}")
    joined = set(strip_pairs(led_map).tolist())
    spacing_at = dict(zip(candidates.tolist(), expected.tolist(), strict=True))

    ids, positions, errors, seen = [], [], [], []
    for row in fillable:
        missing = int(gaps[row])
        fractions = np.arange(1, missing + 1) / (missing + 1)
        ids.extend(led_map.ids[row] + np.arange(1, missing + 1))
        start, end = led_map.positions[row], led_map.positions[row + 1]
        arriving, leaving = gap_ends(led_map, row, joined)
        length = spacing_at[row] * (missing + 1)
        if shape == CURVED:
            positions.extend(
                curve_between(start, end, arriving, leaving, length, missing)
            )
        else:
            positions.extend(start + fractions[:, None] * (end - start))
        errors.extend(
            led_map.errors[row] * (1 - fractions) + led_map.errors[row + 1] * fractions
        )
        both = led_map.seen_from[row] + led_map.seen_from[row + 1]
        seen.extend([both] * missing)

    logger.debug(f"filled {len(ids)} LEDs")
    order = np.argsort(np.concatenate([led_map.ids, ids]), kind="stable")
    seen_from = led_map.seen_from + tuple(seen)
    return led_map.changed(
        ids=np.concatenate([led_map.ids, ids])[order],
        positions=np.concatenate([led_map.positions, positions])[order],
        orientations=np.concatenate([led_map.orientations, np.zeros((len(ids), 3, 3))])[
            order
        ],
        errors=np.concatenate([led_map.errors, errors])[order],
        kinds=np.concatenate([led_map.kinds, np.full(len(ids), INTERPOLATED, np.int8)])[
            order
        ],
        seen_from=tuple(seen_from[i] for i in order),
    )


def strip_pairs(led_map: LedMap) -> np.ndarray:
    """Rows joined to the next row by a run of strip: the next LED up, and
    close enough not to be a jump across the model. The first of each pair.

    A step too long for the map may still be a strip's own: one install can mix
    strips of different densities. See sparse_spacing."""
    rows = led_map.neighbours()
    steps = np.linalg.norm(
        led_map.positions[rows + 1] - led_map.positions[rows], axis=1
    )
    joined = steps < MAX_STRIP_DISTANCE
    at = led_map.ids[rows]
    for step in np.flatnonzero(~joined):
        first = np.searchsorted(at, at[step] - LOCAL_SPACING_REACH, side="left")
        last = np.searchsorted(at, at[step] + LOCAL_SPACING_REACH, side="right")
        for side in (steps[first:step], steps[step + 1 : last]):
            spacing = sparse_spacing(side)
            if spacing and steps[step] < MAX_STRIP_DISTANCE * spacing:
                joined[step] = True
    return rows[joined]


def sparse_spacing(steps: np.ndarray):
    """The spacing of the sparser strip these steps run along, or None when
    they don't: a strip's steps are nearly all long and alike. Those between
    LEDs placed badly are any length, and jumps have strip between them."""
    if len(steps) < MIN_STEPS_TO_JUDGE:
        return None
    long = steps[steps >= MAX_STRIP_DISTANCE]
    if len(long) < SPARSE_SHARE * len(steps):
        return None
    spacing = float(np.median(long))
    alike = np.abs(long - spacing) < SPARSE_AGREEMENT * spacing
    return spacing if np.mean(alike) >= SPARSE_SHARE else None


def gap_ends(led_map: LedMap, row: int, joined: set) -> tuple:
    """Which way the strip arrives at a gap starting after this row, and
    leaves the row after it, from the LEDs outside the gap: two on a side
    give a quadratic's slope, which doesn't lag a bend as one step does.
    None for a side with no strip outside the gap."""
    p = led_map.positions
    arriving = leaving = None

    if row - 2 in joined and row - 1 in joined:
        arriving = _unit(3 * p[row] - 4 * p[row - 1] + p[row - 2])
    elif row - 1 in joined:
        arriving = _unit(p[row] - p[row - 1])

    after = row + 1
    if after in joined and after + 1 in joined:
        leaving = _unit(-3 * p[after] + 4 * p[after + 1] - p[after + 2])
    elif after in joined:
        leaving = _unit(p[after + 1] - p[after])

    return arriving, leaving


def curve_between(start, end, arriving, leaving, length, missing: int) -> np.ndarray:
    """(missing, 3): LEDs evenly along a cubic Bezier from start to end,
    leaving start the way the strip arrives and reaching end the way it
    leaves. A side with no direction leaves along the chord, so a gap with
    none either side comes out straight: the one time a curve is a line.

    The handles are as long as make the curve as long as the strip between
    the ends should be, where that can be done: the strip's length is the one
    thing known for sure about the gap. Where it can't (the chord already that
    long, as round a panel's corner where the wire runs longer between pixels;
    a turn too sharp to stretch that far) or shouldn't (a strip running nearly
    along the chord, whose length jitter has stretched), they follow a
    circular arc through the turn instead."""
    chord = end - start
    across = _unit(chord)
    arriving = across if arriving is None else arriving
    leaving = across if leaving is None else leaving
    shares = np.arange(1, missing + 1) / (missing + 1)
    s = np.linspace(0.0, 1.0, CURVE_SAMPLES)

    def measured(reach):
        controls = (start, start + arriving * reach, end - leaving * reach, end)
        return controls, _run_along(_bezier(controls, s))

    nearly_straight = min(np.dot(arriving, across), np.dot(leaving, across)) >= (
        np.cos(np.radians(NEARLY_STRAIGHT_DEG))
    )
    if (
        nearly_straight
        or np.linalg.norm(chord) >= length
        or measured(length)[1][-1] < length
    ):
        controls, run = measured(arc_reach(np.linalg.norm(chord), arriving, leaving))
        return _bezier(controls, np.interp(shares * run[-1], run, s))

    low, high = 0.0, length
    for _ in range(CURVE_SEARCH_STEPS):
        middle = (low + high) / 2
        if measured(middle)[1][-1] < length:
            low = middle
        else:
            high = middle

    controls, run = measured((low + high) / 2)
    return _bezier(controls, np.interp(shares * run[-1], run, s))


def arc_reach(chord: float, arriving, leaving) -> float:
    """How long a cubic Bezier's handles are to follow a circular arc that
    turns from arriving to leaving across this chord: a third of the chord
    when they turn the same way."""
    turn = np.arccos(np.clip(np.dot(arriving, leaving), -1.0, 1.0))
    if turn < 1e-6:
        return chord / 3
    return chord * (4 / 3) * np.tan(turn / 4) / (2 * np.sin(turn / 2))


def _run_along(points: np.ndarray) -> np.ndarray:
    """How far along points each one is, from the first."""
    steps = np.linalg.norm(np.diff(points, axis=0), axis=1)
    return np.concatenate([[0.0], np.cumsum(steps)])


def _bezier(controls, s: np.ndarray) -> np.ndarray:
    b0, b1, b2, b3 = controls
    s = s[:, None]
    return (
        (1 - s) ** 3 * b0
        + 3 * (1 - s) ** 2 * s * b1
        + 3 * (1 - s) * s**2 * b2
        + s**3 * b3
    )


def _unit(vector) -> np.ndarray:
    length = np.linalg.norm(vector)
    return vector / length if length > 0 else np.zeros(3)


def strip_directions(led_map: LedMap) -> np.ndarray:
    """(n, 3): which way the strip runs through each LED, towards the next
    LED up, from the one before to the one after. At a strip's end, from the
    one neighbour it has. Zero for an LED with no strip either side."""
    positions = led_map.positions
    rows = strip_pairs(led_map)
    after, before = positions.copy(), positions.copy()
    after[rows] = positions[rows + 1]
    before[rows + 1] = positions[rows]

    along = after - before
    lengths = np.linalg.norm(along, axis=1, keepdims=True)
    return np.divide(along, lengths, out=np.zeros_like(along), where=lengths > 0)


def facing(normal, along=None) -> np.ndarray:
    """An orientation, its columns along, across and out of the LED, facing
    this way and lying along this, squared to it. Zero with no normal.

    With no strip to lie along, it lies along the map's x, or its z for an
    LED facing within END_ON_DEG of x: an LED facing straight down then lies
    flat."""
    normal = np.asarray(normal, dtype=float)
    length = np.linalg.norm(normal)
    if length < 1e-9:
        return np.zeros((3, 3))
    normal = normal / length

    for lies in (along, (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)):
        if lies is None:
            continue
        lies = np.asarray(lies, dtype=float)
        lies = lies - np.dot(lies, normal) * normal
        # nearer the normal than this, what is left of it is only jitter
        if np.linalg.norm(lies) > np.sin(np.radians(END_ON_DEG)):
            lies = lies / np.linalg.norm(lies)
            return np.column_stack([lies, np.cross(normal, lies), normal])
    raise AssertionError("x and z can't both run along one normal")


def filled_runs(led_map: LedMap):
    """(before, after): the rows either side of each run of gap-filled LEDs,
    where both are on the strip it fills."""
    filled = led_map.kinds == INTERPOLATED
    row = 0
    while row < len(led_map):
        if not filled[row]:
            row += 1
            continue
        before = row - 1
        while row < len(led_map) and filled[row]:
            row += 1
        if before >= 0 and row < len(led_map):
            if led_map.ids[row] - led_map.ids[before] == row - before:
                yield before, row


def turned_across_gaps(led_map: LedMap, orientations: np.ndarray) -> np.ndarray:
    """Each gap-filled LED turned part way from the LED before its gap to the
    one after, by as much of the way as it is placed: the shortest turn
    between them. A gap with either end not worked out is left as it is."""
    orientations = orientations.copy()
    ids = led_map.ids
    for before, after in filled_runs(led_map):
        if not (orientations[before].any() and orientations[after].any()):
            continue
        first = viser.transforms.SO3.from_matrix(orientations[before])
        turn = (
            first.inverse() @ viser.transforms.SO3.from_matrix(orientations[after])
        ).log()
        for row in range(before + 1, after):
            share = (ids[row] - ids[before]) / (ids[after] - ids[before])
            orientations[row] = (
                first @ viser.transforms.SO3.exp(turn * share)
            ).as_matrix()
    return orientations


def add_orientations(led_map: LedMap) -> LedMap:
    """Which way each LED lies: along its strip, facing as far towards the
    cameras that saw it as being square to the strip allows. An LED with no
    strip either side, or one seen from within END_ON_DEG of straight along its
    strip, faces the cameras. A gap-filled LED is turned part way between the
    LEDs either side of its gap, as it is placed part way between them."""
    along = strip_directions(led_map)
    orientations = np.zeros((len(led_map), 3, 3))
    for row, views in enumerate(led_map.seen_from):
        cameras = [led_map.cameras[v].position for v in views if v in led_map.cameras]
        if not cameras:
            continue
        towards = np.mean(cameras, axis=0) - led_map.positions[row]
        square = towards - np.dot(towards, along[row]) * along[row]
        aside = np.linalg.norm(square) / max(np.linalg.norm(towards), 1e-9)
        if aside > np.sin(np.radians(END_ON_DEG)):
            orientations[row] = facing(square, along[row])
        else:
            # facing along its strip, so there is no lying along it as well
            orientations[row] = facing(towards)
    return led_map.changed(orientations=turned_across_gaps(led_map, orientations))
