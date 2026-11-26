from pathlib import Path
from tempfile import TemporaryDirectory
import pycolmap

from marimapper.database_populator import DEFAULT_CAMERA_MODEL, populate_database
from marimapper.led import LED3D, LED2D, get_view_ids
from marimapper.model import binary_to_led_map_3d
from marimapper.utils import SupressLogging
from multiprocessing import get_logger

logger = get_logger()

# any fixed number: what matters is that every rebuild uses the same one
RANDOM_SEED = 0


def sfm(
    leds_2d: list[LED2D],
    camera_model: str = DEFAULT_CAMERA_MODEL,
    camera_fov: int = 60,
) -> list[LED3D]:
    """Reconstruct a 3D map from 2D detections, all views sharing one camera."""
    if len(leds_2d) == 0:
        logger.debug("no leds :(")
        return []

    logger.debug("Reconstructing science...")

    if len(get_view_ids(leds_2d)) <= 1:
        logger.debug("<= 1 view :(")
        return []

    with TemporaryDirectory() as temp_dir:
        database_path = Path(temp_dir, "database.db")

        populate_database(database_path, leds_2d, camera_model, camera_fov)

        options = pycolmap.IncrementalPipelineOptions()
        options.triangulation.ignore_two_view_tracks = False  # used to be true
        options.min_num_matches = 9  # default 15
        options.mapper.abs_pose_min_num_inliers = 9  # default 30
        options.mapper.init_min_num_inliers = 50  # used to be 100
        # colmap's defaults, set because they matter: intrinsics are refined from
        # every view, not taken from the stated fov
        options.ba_refine_focal_length = True
        options.ba_refine_extra_params = True

        # colmap samples at random: unseeded, the same scans gave visibly
        # different maps from one rebuild to the next, worst with OPENCV
        pycolmap.set_random_seed(RANDOM_SEED)

        with SupressLogging():
            pycolmap.incremental_mapping(
                database_path=database_path,
                image_path=temp_dir,
                output_path=temp_dir,
                options=options,
            )

        # NOTE: colmap may return more maps than "0", but only the first is used:
        # others would have no transform relative to it.

        leds_3d = []
        for map_id in range(0, 10):
            if not Path(temp_dir, f"{map_id}", "points3D.bin").exists():
                break

            new_map = binary_to_led_map_3d(Path(temp_dir))

            logger.debug(
                f"sfm managed to reconstruct {len(new_map)} leds in map {map_id}"
            )

            leds_3d = new_map if len(new_map) > len(leds_3d) else leds_3d

        return leds_3d
