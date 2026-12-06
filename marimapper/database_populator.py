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

# How wide, in pixels, the frame detections are drawn on. Detections are
# normalised so the geometry is the same at any size, but colmap's error
# limits are in pixels, so this sets how far off a detection may be before it
# is thrown out: about a webcam's width keeps those limits what colmap meant.
# At 2000, good detections of LEDs close up (blobs, not points) were thrown
# out and LEDs placed twice: a 300-view scan merged 290 LEDs, here 94, with
# the gaps between neighbours as even. At 6000 it split into two maps.
ARBITRARY_SCALE = 640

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
        features[led.view_id][led.led_id] = np.array((led.u, led.v)) * ARBITRARY_SCALE

    return features


def seen_by_view(leds: list[LED2D], views: set) -> np.ndarray:
    """For each view, which LED ids it detected: a row of booleans per view."""
    seen = np.zeros((max(views) + 1, max(led.led_id for led in leds) + 1), bool)
    seen[[led.view_id for led in leds], [led.led_id for led in leds]] = True
    return seen


def shared_leds(seen_1: np.ndarray, seen_2: np.ndarray) -> np.ndarray:
    """The LEDs both views saw, as colmap's matches: each keypoint to itself.

    Done with arrays, not a loop over ids: a 300-view scan has 44,000 pairs,
    and checking each id in Python took two minutes of every rebuild."""
    both = np.flatnonzero(seen_1 & seen_2).astype(np.uint32)
    return np.stack([both, both], axis=1)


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
    seen = seen_by_view(leds, views)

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
            matches = shared_leds(seen[view_1_id], seen[view_2_id])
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
