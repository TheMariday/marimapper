"""The colmap database a reconstruction is solved from.

Each LED's detection is a keypoint filed at the LED's own index, so views
match on index; colmap solves the camera poses and the shared lens.
"""

from itertools import combinations
from math import radians, tan
from multiprocessing import get_logger
from pathlib import Path

import numpy as np
import pycolmap

from marimapper.led import LED2D, get_view_ids

# detections are normalised, so any frame size does if used throughout
ARBITRARY_SCALE = 2000

# colmap's lens models, simplest first:
# https://github.com/colmap/colmap/blob/main/src/colmap/sensor/models.h
CAMERA_MODELS = ("SIMPLE_PINHOLE", "SIMPLE_RADIAL", "OPENCV", "FULL_OPENCV")
# the fewest lens values to fit, so it places cameras from the fewest LEDs
DEFAULT_CAMERA_MODEL = "SIMPLE_PINHOLE"

# colmap's CALIBRATED configuration: a pair whose relative pose is solvable
EXTRA_PARAMETERS = {
    "SIMPLE_PINHOLE": 0,
    "SIMPLE_RADIAL": 1,
    "OPENCV": 4,
    "FULL_OPENCV": 8,
}
CALIBRATED = 2

logger = get_logger()


def camera_parameters(model: str, focal: float, centre: float) -> list:
    if model not in EXTRA_PARAMETERS:
        raise ValueError(f"Unknown camera model: {model}")

    axes = (
        [focal, centre, centre]
        if model.startswith("SIMPLE")
        else [
            focal,
            focal,
            centre,
            centre,
        ]
    )
    return axes + [0.0] * EXTRA_PARAMETERS[model]


def make_camera(model: str, fov_in_degrees: int) -> pycolmap.Camera:
    centre = ARBITRARY_SCALE / 2.0
    focal = centre / tan(radians(fov_in_degrees / 2.0))

    return pycolmap.Camera(
        model=model,
        width=ARBITRARY_SCALE,
        height=ARBITRARY_SCALE,
        params=camera_parameters(model, focal, centre),
    )


def keypoints_by_view(leds: list[LED2D], views: set) -> np.ndarray:
    """Every view's LEDs as keypoints filed at their LED id: the index is the match."""
    widest = max(led.led_id for led in leds) + 1
    features = np.zeros((max(views) + 1, widest, 2))

    for led in leds:
        features[led.view_id][led.led_id] = (
            np.array((led.point.u(), led.point.v())) * ARBITRARY_SCALE
        )

    return features


def shared_leds(view_1: np.ndarray, view_2: np.ndarray) -> np.ndarray:
    return np.array(
        [[i, i] for i in range(len(view_1)) if view_1[i].any() and view_2[i].any()],
        dtype=np.uint32,
    )


def populate_database(
    db_path: Path,
    leds: list[LED2D],
    camera_model: str = DEFAULT_CAMERA_MODEL,
    fov_in_degrees: int = 60,
):
    """Build the colmap database for a set of 2D detections, one camera for all views."""
    logger.debug(f"Populating sfm database with {len(leds)} leds, path: {db_path}")
    views = get_view_ids(leds)
    features = keypoints_by_view(leds, views)

    db = pycolmap.Database(str(db_path))
    try:
        camera_id = db.write_camera(make_camera(camera_model, fov_in_degrees))

        # in view order, so colmap's 1-based image ids are view_id + 1
        image_ids = [
            db.write_image(pycolmap.Image(name=str(view), camera_id=camera_id))
            for view in range(max(views) + 1)
        ]
        logger.debug(f"populated {len(image_ids)} views from one camera")

        for image_id, keypoints in zip(image_ids, features, strict=True):
            db.write_keypoints(image_id, keypoints.astype(np.float32))

        for view_1_id, view_2_id in combinations(views, 2):
            matches = shared_leds(features[view_1_id], features[view_2_id])
            if not len(matches):
                continue

            geometry = pycolmap.TwoViewGeometry()
            geometry.config = CALIBRATED
            geometry.inlier_matches = matches
            db.write_two_view_geometry(
                image_ids[view_1_id], image_ids[view_2_id], geometry
            )
    finally:
        db.close()
