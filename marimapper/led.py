"""LEDs where the cameras saw them, and the map solved from them.

A detection is one LED in one camera's picture. A solved map is a `LedMap`:
arrays, one row per LED placed, ids ascending and unique, so the next LED up
the strip is the next row and the whole map moves, scales or draws at once.
"""

from dataclasses import dataclass, field, replace
from enum import Enum
from functools import cached_property
from multiprocessing import get_logger

import numpy as np

from marimapper import palette
from marimapper.curves import curve_between, unit

logger = get_logger()

# the highest LED id anything handles: ranges and strips hold one entry per
# id, so a bigger one is memory nobody has. The largest driver addresses 9,600.
MAX_LED_ID = 1_000_000

# neighbouring LEDs farther apart than this many times the spacing nearby are
# a jump across the model, not a run of strip
MAX_STRIP_DISTANCE = 1.50
# with fewer neighbouring pairs nearby than this, a step would be judged mostly
# against itself, a jump as much as any: it is judged against 1.0, the spacing
# a map is rescaled to, instead
MIN_STRIP_PAIRS = 5

# how a filled gap runs between its ends: a straight line, or a curve that
# leaves and arrives the way the strip does either side of it
STRAIGHT = "straight"
CURVED = "curved"
GAP_SHAPES = (STRAIGHT, CURVED)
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
    """A solved map. Never changed in place: each step makes a new one.

    What is worked out from its rows, spacing_nearby and strip_pairs, is
    worked out once a map and kept with it, pickled with it too: the solver
    works it out to orient the LEDs, and the 3D view draws with the same."""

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

    @cached_property
    def spacing_nearby(self) -> np.ndarray:
        """(n,): how far apart the LEDs around each row are, local_spacing's,
        or 1, what rescale makes the map's, with fewer than MIN_STRIP_PAIRS
        neighbouring pairs nearby to go by."""
        return local_spacing(self, self.ids, min_pairs=MIN_STRIP_PAIRS, fallback=1.0)

    @cached_property
    def strip_pairs(self) -> np.ndarray:
        """Rows joined to the next row by a run of strip: the next LED up, and
        close enough for the spacing nearby not to be a jump across the model,
        as a strip denser or sparser than the rest has its own. The first of
        each pair."""
        rows = self.neighbours()
        steps = np.linalg.norm(self.positions[rows + 1] - self.positions[rows], axis=1)
        return rows[steps < MAX_STRIP_DISTANCE * self.spacing_nearby[rows]]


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


def local_spacing(
    led_map: LedMap, ids: np.ndarray, min_pairs: int = 1, fallback: float = None
) -> np.ndarray:
    """For each id, the median step between placed neighbours within
    LOCAL_SPACING_REACH ids of it. Where fewer than min_pairs are, fallback:
    by default the whole map's spacing, or 1 (what rescale makes it) where the
    map has no neighbours at all."""
    if fallback is None:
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
            np.median(steps[start:end]) if end - start >= min_pairs else fallback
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
    most max_missing long and every LED placed, with the two either side,
    comes out about as far from the next as the strip's LEDs are: neither
    closer than min_distance nor further than max_distance of that apart.

    How far apart LEDs should be is judged from the neighbours nearby, not
    the whole map: one install can mix strips of different densities (a
    tractor had LEDs four times closer on one run than the rest), and against
    the whole map's spacing the gaps on the minority strip never fit. With
    fewer than MIN_STRIP_PAIRS neighbours nearby, as LedMap.strip_pairs, the
    whole map's: judged by one or two, a jump across the model passed for
    the strip, and a curve ran into its gap the way the jump went."""
    if shape not in GAP_SHAPES:
        raise ValueError(f"no gap shape {shape!r}: {', '.join(GAP_SHAPES)}")
    if len(led_map) < 2:
        return led_map

    gaps = np.diff(led_map.ids) - 1
    lengths = np.linalg.norm(np.diff(led_map.positions, axis=0), axis=1)
    candidates = np.flatnonzero((gaps >= 1) & (gaps <= max_missing))
    if not len(candidates):
        return led_map
    expected = local_spacing(
        led_map, led_map.ids[candidates], min_pairs=MIN_STRIP_PAIRS
    )
    # no line between the ends is shorter than the one straight across, so
    # at least one step is too far apart where that one's share already is
    near = lengths[candidates] / (gaps[candidates] + 1) < max_distance * expected
    candidates, expected = candidates[near], expected[near]

    p = led_map.positions
    ids, positions, errors, seen = [], [], [], []
    for row, spacing in zip(candidates, expected, strict=True):
        missing = int(gaps[row])
        fractions = np.arange(1, missing + 1) / (missing + 1)
        start, end = p[row], p[row + 1]
        if shape == CURVED:
            from_start = into_gap(led_map, row, -1, spacing)
            from_end = into_gap(led_map, row + 1, 1, spacing)
            length = spacing * (missing + 1)  # what the strip across the gap is
            filled = curve_between(start, end, from_start, from_end, fractions, length)
        else:
            filled = start + fractions[:, None] * (end - start)
        steps = np.linalg.norm(np.diff(np.vstack([start, filled, end]), axis=0), axis=1)
        if not (
            (steps > min_distance * spacing) & (steps < max_distance * spacing)
        ).all():
            continue
        ids.extend(led_map.ids[row] + np.arange(1, missing + 1))
        positions.extend(filled)
        errors.extend(
            led_map.errors[row] * (1 - fractions) + led_map.errors[row + 1] * fractions
        )
        both = led_map.seen_from[row] + led_map.seen_from[row + 1]
        seen.extend([both] * missing)
    if not ids:
        return led_map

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


def into_gap(led_map: LedMap, row: int, outwards: int, spacing: float):
    """Which way the strip runs into a gap from this row, at its edge, judged
    from the next two rows outwards (-1 is down the strip, 1 up it): a
    quadratic's slope, which doesn't lag a bend as one step does. From one
    where there is only one, and None with no strip outside the gap, going by
    how far apart LEDs are nearby."""
    run = [row]
    for further in (row + outwards, row + 2 * outwards):
        if not 0 <= further < len(led_map):
            break
        step = np.linalg.norm(led_map.positions[further] - led_map.positions[run[-1]])
        next_led = led_map.ids[further] - led_map.ids[run[-1]] == outwards
        if not next_led or step >= MAX_STRIP_DISTANCE * spacing:
            break
        run.append(further)

    if len(run) == 1:
        return None
    p = led_map.positions[run]
    return unit(p[0] - p[1] if len(run) == 2 else 3 * p[0] - 4 * p[1] + p[2])


def facing(normal, along=None) -> np.ndarray:
    """An orientation, its columns along, across and out of the LED: lying
    along this unit vector, and facing this way as far as being square to it
    allows. Zero with no normal.

    Facing within END_ON_DEG of along, or with nothing to lie along, it faces
    this way and lies along the map's x, or its z for an LED facing within
    END_ON_DEG of x: an LED facing straight down then lies flat."""
    normal = unit(np.asarray(normal, dtype=float))
    if not normal.any():
        return np.zeros((3, 3))
    # nearer each other than this, what is left of one off the other is jitter
    off_end = np.sin(np.radians(END_ON_DEG))

    if along is not None and np.any(along):
        along = np.asarray(along, dtype=float)
        square = normal - np.dot(normal, along) * along
        if np.linalg.norm(square) > off_end:
            square = unit(square)
            return np.column_stack([along, np.cross(square, along), square])
    for lies in (np.array([1.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0])):
        lies = lies - np.dot(lies, normal) * normal
        if np.linalg.norm(lies) > off_end:
            lies = unit(lies)
            return np.column_stack([lies, np.cross(normal, lies), normal])
    raise AssertionError("x and z can't both run along one normal")
