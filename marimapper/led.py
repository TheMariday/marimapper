"""LEDs where the cameras saw them, and the map solved from them.

A detection is one LED in one camera's picture. A solved map is a `LedMap`:
arrays, one row per LED placed, ids ascending and unique, so the next LED up
the strip is the next row and the whole map moves, scales or draws at once.
"""

from dataclasses import dataclass, field, replace
from enum import Enum
from multiprocessing import get_logger

import numpy as np

from marimapper import palette

logger = get_logger()

# the highest LED id anything handles: ranges and strips hold one entry per
# id, so a bigger one is memory nobody has. The largest driver addresses 9,600.
MAX_LED_ID = 1_000_000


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
    # placed twice from cameras that disagreed: measured, unlike a gap filled
    LEDInfo.MERGED: palette.BLUE,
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
    normals: np.ndarray  # (n, 3); zero until worked out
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
        driver's file reader has to hand."""
        ids = sorted(positions)
        seen_from, kinds = seen_from or {}, kinds or {}
        errors, normals = errors or {}, normals or {}
        return cls(
            ids=np.array(ids, dtype=np.int64),
            positions=np.array([positions[i] for i in ids], dtype=float).reshape(-1, 3),
            normals=np.array(
                [normals.get(i, (0.0, 0.0, 0.0)) for i in ids], dtype=float
            ).reshape(-1, 3),
            errors=np.array([errors.get(i, 0.0) for i in ids], dtype=float),
            kinds=np.array(
                [kinds.get(i, LEDInfo.RECONSTRUCTED).value for i in ids], dtype=np.int8
            ),
            cameras={view.view_id: view for view in cameras},
            seen_from=tuple(tuple(seen_from.get(i, ())) for i in ids),
        )

    def __len__(self) -> int:
        return len(self.ids)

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
) -> LedMap:
    """Place the LEDs missing between two placed ones, evenly along the line
    between them, where the gap is at most max_missing long and its ends
    are about as far apart as that many LEDs should be.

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

    ids, positions, errors, seen = [], [], [], []
    for row in fillable:
        missing = int(gaps[row])
        fractions = np.arange(1, missing + 1) / (missing + 1)
        ids.extend(led_map.ids[row] + np.arange(1, missing + 1))
        start, end = led_map.positions[row], led_map.positions[row + 1]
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
        normals=np.concatenate([led_map.normals, np.zeros((len(ids), 3))])[order],
        errors=np.concatenate([led_map.errors, errors])[order],
        kinds=np.concatenate([led_map.kinds, np.full(len(ids), INTERPOLATED, np.int8)])[
            order
        ],
        seen_from=tuple(seen_from[i] for i in order),
    )


def add_normals(led_map: LedMap) -> LedMap:
    """Each LED's normal points from it towards the average of the cameras
    that saw it: the surface it is on faces them."""
    normals = np.zeros_like(led_map.positions)
    for row, views in enumerate(led_map.seen_from):
        cameras = [led_map.cameras[v].position for v in views if v in led_map.cameras]
        if not cameras:
            continue
        towards = np.mean(cameras, axis=0) - led_map.positions[row]
        length = np.linalg.norm(towards)
        if length > 0:
            normals[row] = towards / length
    return led_map.changed(normals=normals)
