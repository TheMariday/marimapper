"""Reading back what colmap solved, as marimapper's LEDs and views."""

from pathlib import Path

import numpy as np
import pycolmap
import viser.transforms as viser_transforms

from marimapper.led import LED3D, View
from marimapper.led import remove_duplicates

# colmap stores world-to-camera; the scene wants where the camera was
WXYZ = [3, 0, 1, 2]  # pycolmap gives quaternions xyzw; viser wants wxyz

# colmap's world is y-down; the scene is y-up. A half turn about x stands
# the map up (a turn, not a mirror), here so exports are upright too.
UPRIGHT = viser_transforms.SO3(np.array([0.0, 1.0, 0.0, 0.0]))


def view_for(image: pycolmap.Image) -> View:
    """Where one scan's camera turned out to be. colmap ids are view_id + 1."""
    world_from_camera = image.cam_from_world.inverse()
    rotation = viser_transforms.SO3(np.asarray(world_from_camera.rotation.quat)[WXYZ])

    return View(
        image.image_id - 1,
        UPRIGHT.apply(np.asarray(world_from_camera.translation)),
        (UPRIGHT @ rotation).wxyz,
    )


def binary_to_led_map_3d(path: Path) -> list[LED3D]:
    reconstruction = pycolmap.Reconstruction(str(Path(path, "0")))
    views = {
        image.image_id: view_for(image) for image in reconstruction.images.values()
    }

    leds = []
    for point in reconstruction.points3D.values():
        track = point.track.elements

        led = LED3D(int(track[0].point2D_idx))
        led.point.position = UPRIGHT.apply(np.asarray(point.xyz))
        led.point.error = float(point.error)
        led.views = [views[element.image_id] for element in track]

        leds.append(led)

    return remove_duplicates(leds)
