"""Which way each LED of a map lies: along its strip, facing the cameras
that saw it. An orientation is a 3x3 matrix: see led.facing."""

import numpy as np
import viser.transforms

from marimapper.led import INTERPOLATED, LedMap, facing, strip_pairs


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
