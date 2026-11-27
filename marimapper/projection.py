"""The map flattened to 2D along one of its axes.

It comes out as (u, v) with v running down, as a scan's do.
"""

import numpy as np

X, Y, Z = 0, 1, 2

# each flattens the axis it is named for: the map seen along that axis
ALONG_X, ALONG_Y, ALONG_Z = "x", "y", "z"

# view -> (the axis it flattens, (u's axis, sign), (v's axis, sign)), as seen
# from where a browser starts: above, in front (+z) and to the right (+x).
# y is up, and v runs down the picture.
AXIS_VIEWS = {
    ALONG_X: (X, (Z, -1), (Y, -1)),  # looking along -x, at the side wall
    ALONG_Y: (Y, (X, 1), (Z, 1)),  # looking down at the floor: far side at the top
    ALONG_Z: (Z, (X, 1), (Y, -1)),  # looking along -z, at the back wall
}


def flattened_axis(view: str) -> int:
    return AXIS_VIEWS[view][0]


def along_axis(points, view: str) -> np.ndarray:
    """(u, v) for each point, the axis `view` flattens dropped. In map units."""
    points = np.asarray(points, dtype=float).reshape(-1, 3)
    _, (u_axis, u_sign), (v_axis, v_sign) = AXIS_VIEWS[view]
    return np.column_stack((u_sign * points[:, u_axis], v_sign * points[:, v_axis]))


def normalised(uv: np.ndarray) -> np.ndarray:
    """Into 0 to 1, from the top left, keeping its shape: the longer side
    spans 0 to 1 and the shorter is centred on the other."""
    uv = np.asarray(uv, dtype=float).reshape(-1, 2)
    if not len(uv):
        return uv

    low, high = uv.min(axis=0), uv.max(axis=0)
    extent = high - low
    longest = extent.max()
    if longest == 0:
        return np.full_like(uv, 0.5)
    return (uv - low) / longest + (1 - extent / longest) / 2
