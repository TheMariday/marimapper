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
# points along a curve, for measuring it and spacing its LEDs along it
CURVE_SAMPLES = 200
# halvings in the search for the handles that fit a curve to its length
CURVE_SEARCH_STEPS = 24
# the longest a curve's handles are stretched to, in LED spacings: a curve
# only guesses a gap with one bend in it, and a long gap between ends close
# together otherwise stretched one out of the model to make up its length
CURVE_MAX_REACH = 8.0
# a gap whose strip runs within this of its chord either side is a straight
# strip's: its ends only look too close from where they were placed, and
# stretching a curve between them would fold it back on itself
STRAIGHT_ENOUGH_DEG = 10.0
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
    fewer than MIN_STRIP_PAIRS neighbours nearby, as strip_pairs, the whole
    map's: judged by one or two, a jump across the model passed for the
    strip, and a curve ran into its gap the way the jump went."""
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


def strip_pairs(led_map: LedMap) -> np.ndarray:
    """Rows joined to the next row by a run of strip: the next LED up, and
    close enough for the spacing nearby not to be a jump across the model, as
    a strip denser or sparser than the rest has its own. The first of each
    pair."""
    rows = led_map.neighbours()
    steps = np.linalg.norm(
        led_map.positions[rows + 1] - led_map.positions[rows], axis=1
    )
    nearby = local_spacing(
        led_map, led_map.ids[rows], min_pairs=MIN_STRIP_PAIRS, fallback=1.0
    )
    return rows[steps < MAX_STRIP_DISTANCE * nearby]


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
    return _unit(p[0] - p[1] if len(run) == 2 else 3 * p[0] - 4 * p[1] + p[2])


def _handled(start, end, from_start, from_end) -> tuple:
    """Which way a curve leaves start and runs into end: along the chord for a
    side with no strip to go by."""
    chord = end - start
    from_start = _unit(chord) if from_start is None else from_start
    from_end = _unit(-chord) if from_end is None else from_end
    return from_start, from_end


def _curve(start, end, from_start, from_end, reach) -> tuple:
    """A cubic Bezier from start to end with handles this long, and how far
    along it each of its CURVE_SAMPLES is."""
    controls = (start, start + from_start * reach, end + from_end * reach, end)
    points = _bezier(controls, np.linspace(0.0, 1.0, CURVE_SAMPLES))
    steps = np.linalg.norm(np.diff(points, axis=0), axis=1)
    return controls, np.concatenate([[0.0], np.cumsum(steps)])


def curve_between(start, end, from_start, from_end, fractions, length) -> np.ndarray:
    """LEDs these fractions of the way along a cubic Bezier from start to end,
    which runs into the gap from either end the way the strip does, or along
    the chord where there is no strip to go by. Its handles follow a circular
    arc through the turn, made longer or shorter until the steps from start
    to each LED to end add up to the strip it fills: length. Its LEDs would
    bunch up or spread out otherwise. Shorter only as far as the chord: where
    even that is longer than the strip, the wire ran long between them,
    round a panel's corner, and the arc is kept. Longer not where the strip
    runs straight through the gap, as nothing says which way it would bow,
    never so far that the curve folds back on itself, and never past
    CURVE_MAX_REACH spacings: a long gap between ends close together is
    left short, and refused, rather than stretched out of the model."""
    from_start, from_end = _handled(start, end, from_start, from_end)
    s = np.linspace(0.0, 1.0, CURVE_SAMPLES)

    def placed(reach) -> tuple:
        """The LEDs evenly along the curve with handles this long, and how
        far it is from start to each of them to end."""
        controls, run = _curve(start, end, from_start, from_end, reach)
        leds = _bezier(controls, np.interp(fractions * run[-1], run, s))
        steps = np.linalg.norm(np.diff(np.vstack([start, leds, end]), axis=0), axis=1)
        return leds, steps.sum()

    chord = np.linalg.norm(end - start)
    reach = arc_reach(chord, from_start, -from_end)
    leds, through = placed(reach)
    across = _unit(end - start)
    # how far each handle points across the gap at the other end
    toward = np.dot(from_start, across), -np.dot(from_end, across)
    if through > length > chord:
        low, high = 0.0, reach  # no handles at all: the chord
    elif through < length and min(toward) < np.cos(np.radians(STRAIGHT_ENOUGH_DEG)):
        # handles as long as the strip bend any curve far enough, but handles
        # pointing at each other must stop short of folding it back
        spacing = length / (len(fractions) + 1)
        longest = max(min(length, CURVE_MAX_REACH * spacing), reach)
        if min(toward) > 0:
            longest = min(longest, folds_beyond(chord, *toward))
        low, high = reach, max(longest, reach)
    else:
        return leds
    for _ in range(CURVE_SEARCH_STEPS):
        middle = (low + high) / 2
        low, high = (middle, high) if placed(middle)[1] < length else (low, middle)
    return placed(high)[0]


def folds_beyond(chord: float, start_toward: float, end_toward: float) -> float:
    """The longest handles a cubic Bezier can have, pointing these shares of
    their length at each other along its chord, before it runs backwards
    along that chord: folds back on itself. Its speed along the chord is a
    quadratic in its control points that stays at or above zero while
    chord - (a + c) * reach >= -sqrt(a * c) * reach."""
    a, c = start_toward, end_toward
    return chord / (a + c - np.sqrt(a * c))


def arc_reach(chord: float, arriving, leaving) -> float:
    """How long a cubic Bezier's handles are to follow a circular arc that
    turns from arriving to leaving across this chord: a third of the chord
    when they turn the same way."""
    turn = np.arccos(np.clip(np.dot(arriving, leaving), -1.0, 1.0))
    if turn < 1e-6:
        return chord / 3
    return chord * (4 / 3) * np.tan(turn / 4) / (2 * np.sin(turn / 2))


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
    """An orientation, its columns along, across and out of the LED: lying
    along this unit vector, and facing this way as far as being square to it
    allows. Zero with no normal.

    Facing within END_ON_DEG of along, or with nothing to lie along, it faces
    this way and lies along the map's x, or its z for an LED facing within
    END_ON_DEG of x: an LED facing straight down then lies flat."""
    normal = _unit(np.asarray(normal, dtype=float))
    if not normal.any():
        return np.zeros((3, 3))
    # nearer each other than this, what is left of one off the other is jitter
    off_end = np.sin(np.radians(END_ON_DEG))

    if along is not None and np.any(along):
        along = np.asarray(along, dtype=float)
        square = normal - np.dot(normal, along) * along
        if np.linalg.norm(square) > off_end:
            square = _unit(square)
            return np.column_stack([along, np.cross(square, along), square])
    for lies in (np.array([1.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0])):
        lies = lies - np.dot(lies, normal) * normal
        if np.linalg.norm(lies) > off_end:
            lies = _unit(lies)
            return np.column_stack([lies, np.cross(normal, lies), normal])
    raise AssertionError("x and z can't both run along one normal")


def filled_runs(led_map: LedMap):
    """(before, after): the rows either side of each run of gap-filled LEDs.
    fill_gaps only fills between two placed LEDs, so both are there."""
    filled = np.concatenate([[0], led_map.kinds == INTERPOLATED, [0]]).astype(int)
    edges = np.flatnonzero(np.diff(filled))  # each run's first row, then its end
    return zip(edges[::2] - 1, edges[1::2], strict=True)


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
        orientations[row] = facing(towards, along[row])
    return led_map.changed(orientations=turned_across_gaps(led_map, orientations))
