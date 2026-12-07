"""Reading back what colmap solved, as marimapper's LEDs and views."""

from pathlib import Path

import numpy as np
import pycolmap
import viser.transforms as viser_transforms

from marimapper.database_populator import ARBITRARY_SCALE
from marimapper.led import LedMap, View, merge_duplicates

WXYZ = [3, 0, 1, 2]  # pycolmap gives quaternions xyzw; viser wants wxyz

# colmap's world is y-down; the scene is y-up. A half turn about x stands
# the map up (a turn, not a mirror), here so exports are upright too.
UPRIGHT = viser_transforms.SO3(np.array([0.0, 1.0, 0.0, 0.0]))


def view_error(image: pycolmap.Image, reconstruction: pycolmap.Reconstruction):
    """The RMS distance from each LED this scan placed, projected back into
    it, to where it saw that LED: a share of the frame's width. None if it
    placed nothing."""
    seen = [p for p in image.points2D if p.has_point3D()]
    if not seen:
        return None
    world = np.array([reconstruction.points3D[p.point3D_id].xyz for p in seen])
    cam_from_world = image.cam_from_world.matrix()
    in_camera = world @ cam_from_world[:, :3].T + cam_from_world[:, 3]
    camera = reconstruction.cameras[image.camera_id]
    projected = np.asarray(camera.img_from_cam(in_camera))
    detected = np.array([p.xy for p in seen])
    pixels = np.sqrt(np.mean(np.sum((projected - detected) ** 2, axis=1)))
    # detections are drawn on a frame ARBITRARY_SCALE wide for colmap
    return float(pixels / ARBITRARY_SCALE)


def view_for(image: pycolmap.Image, error: float | None = None) -> View:
    """Where one scan's camera turned out to be. colmap ids are view_id + 1."""
    # colmap stores world-to-camera; the scene wants where the camera was
    world_from_camera = image.cam_from_world.inverse()
    rotation = viser_transforms.SO3(np.asarray(world_from_camera.rotation.quat)[WXYZ])

    return View(
        image.image_id - 1,
        UPRIGHT.apply(np.asarray(world_from_camera.translation)),
        tuple(float(w) for w in (UPRIGHT @ rotation).wxyz),
        error,
    )


def face_as_first_scan(reconstruction: pycolmap.Reconstruction) -> None:
    """Turn the map as the lowest-numbered placed scan's camera saw it.

    colmap orients a map as the first camera of the pair it starts from, and
    adding a scan can change that pair: on the example, the whole map turned
    137 degrees from one rebuild to the next. Turned so the same scan's camera
    faces the same way every time, the map holds still as scans are added,
    and a turn set with the handle stays right.
    """
    placed = reconstruction.reg_image_ids()
    if not placed:
        return
    pose = reconstruction.images[min(placed)].cam_from_world
    reconstruction.transform(pycolmap.Sim3d(1.0, pose.rotation, pose.translation))


def binary_to_led_map_3d(path: Path) -> LedMap:
    reconstruction = pycolmap.Reconstruction(str(Path(path, "0")))
    face_as_first_scan(reconstruction)

    points = list(reconstruction.points3D.values())
    if not points:
        return LedMap.empty()

    # a keypoint is filed at its LED's index, so the index is the LED
    ids = [int(point.track.elements[0].point2D_idx) for point in points]
    positions = UPRIGHT.apply(np.array([point.xyz for point in points]))
    errors = [float(point.error) for point in points]
    seen_from = [
        tuple(element.image_id - 1 for element in point.track.elements)
        for point in points
    ]
    ids, positions, errors, kinds, seen_from = merge_duplicates(
        ids, positions, errors, seen_from
    )

    # the cameras that placed something: colmap's image ids are view ids + 1
    placed = {view for views in seen_from for view in views}
    cameras = {
        image.image_id - 1: view_for(image, view_error(image, reconstruction))
        for image in reconstruction.images.values()
        if image.image_id - 1 in placed
    }
    return LedMap(
        ids=ids,
        positions=positions,
        normals=np.zeros_like(positions),
        errors=errors,
        kinds=kinds,
        cameras=cameras,
        seen_from=seen_from,
    )
