from pathlib import Path
from tempfile import TemporaryDirectory
import pycolmap

from marimapper.database_populator import DEFAULT_CAMERA_MODEL, populate_database
from marimapper.led import LED2D, LedMap, get_view_ids
from marimapper.model import binary_to_led_map_3d, largest_map
from marimapper.utils import SupressLogging
from multiprocessing import get_logger

logger = get_logger()

# any fixed number: what matters is that every rebuild uses the same one
RANDOM_SEED = 0


def mapping_options() -> pycolmap.IncrementalPipelineOptions:
    """How colmap is told to build a map from LED detections."""
    options = pycolmap.IncrementalPipelineOptions()
    options.triangulation.ignore_two_view_tracks = False  # used to be true
    options.min_num_matches = 9  # default 15
    options.mapper.abs_pose_min_num_inliers = 9  # default 30
    options.mapper.init_min_num_inliers = 50  # used to be 100
    # colmap's defaults, set because they matter: intrinsics are refined from
    # every view, not taken from the stated fov
    options.ba_refine_focal_length = True
    options.ba_refine_extra_params = True
    return options


def sfm(
    leds_2d: list[LED2D],
    camera_model: str = DEFAULT_CAMERA_MODEL,
    camera_fov: int = 60,
) -> LedMap:
    """Reconstruct a 3D map from 2D detections, all views sharing one camera."""
    if len(leds_2d) == 0:
        logger.debug("no leds :(")
        return LedMap.empty()

    logger.debug("Reconstructing science...")

    if len(get_view_ids(leds_2d)) <= 1:
        logger.debug("<= 1 view :(")
        return LedMap.empty()

    # on Windows database.db can still be held open for a moment (by colmap, a
    # virus scanner or the search indexer), and a failed cleanup would throw
    # away a finished map: a few kilobytes left in the temp folder is better
    with TemporaryDirectory(
        prefix="marimapper_", ignore_cleanup_errors=True
    ) as temp_dir:
        database_path = Path(temp_dir, "database.db")

        populate_database(database_path, leds_2d, camera_model, camera_fov)

        # colmap samples at random: unseeded, the same scans gave visibly
        # different maps from one rebuild to the next, worst with OPENCV
        pycolmap.set_random_seed(RANDOM_SEED)

        with SupressLogging():
            pycolmap.incremental_mapping(
                database_path=database_path,
                image_path=temp_dir,
                output_path=temp_dir,
                options=mapping_options(),
            )

        # colmap may make more than one map; only the largest is drawn
        map_dir = largest_map(Path(temp_dir))
        if map_dir is None:
            logger.debug("sfm could not reconstruct anything")
            return LedMap.empty()

        leds_3d = binary_to_led_map_3d(map_dir)
        logger.debug(f"sfm managed to reconstruct {len(leds_3d)} leds")
        return leds_3d
