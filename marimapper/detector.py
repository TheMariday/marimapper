from dataclasses import dataclass

import cv2
import logging
from typing import Callable, Optional
import numpy as np

from marimapper import palette
from marimapper.camera import Camera

logger = logging.getLogger(__name__)

# The marks are sized for a frame this wide, the preview's. A bigger frame is
# shrunk to it, so its marks are drawn bigger to arrive the same: a one-pixel
# line on a 1080p frame all but vanished.
MARK_WIDTH = 640
MARKER_SIZE = 100


@dataclass(frozen=True)
class Spot:
    """The brightest thing in a frame: where it is, as a Detection's u and v,
    and the outlines found, for marking the preview."""

    u: float
    v: float
    contours: tuple = ()


def contour_brightness(image: np.ndarray, contour: np.ndarray) -> tuple:
    """The sum of all pixels within a contour, masked within its bounding box."""
    x, y, width, height = cv2.boundingRect(contour)
    region = image[y : y + height, x : x + width]
    mask = np.zeros(region.shape[:2], dtype=np.uint8)
    cv2.drawContours(mask, [contour], -1, 255, -1, offset=(-x, -y))
    masked_image = cv2.bitwise_and(region, region, mask=mask)
    return cv2.sumElems(masked_image)  # per channel: only the first is used


def find_led_in_image(image: np.ndarray, threshold: int = 128) -> Optional[Spot]:

    if len(image.shape) > 2:
        image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    _, image_thresh = cv2.threshold(image, threshold, 255, cv2.THRESH_TOZERO)

    contours, _ = cv2.findContours(image_thresh, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)

    if len(contours) == 0:
        return None

    brightest_contour = sorted(
        contours, key=lambda c: contour_brightness(image, c), reverse=True
    )[0]

    moments = cv2.moments(brightest_contour)

    # a contour with no area (a line of pixels, or one pixel) has no centre
    # by its moments: dividing by nothing put it at the frame's top left
    if moments["m00"] <= 0:
        return None

    center_u = moments["m10"] / moments["m00"]
    center_v = moments["m01"] / moments["m00"]

    img_height, img_width = image.shape

    center_u = center_u / img_width
    v_offset = (img_width - img_height) / 2.0
    center_v = (center_v + v_offset) / img_width

    return Spot(float(center_u), float(center_v), tuple(contours))


def draw_led_detections(image: cv2.Mat, led_detection: Optional[Spot]) -> np.ndarray:
    render_image = (
        image if len(image.shape) == 3 else cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    )

    if led_detection is None:
        return render_image

    img_height = render_image.shape[0]
    img_width = render_image.shape[1]
    scale = max(1.0, img_width / MARK_WIDTH)
    thickness = max(1, round(scale))

    # the LED lit now, white as its stripe; grey, so BGR or RGB alike
    cv2.drawContours(render_image, led_detection.contours, -1, palette.LIT, thickness)

    u_abs = int(led_detection.u * img_width)

    v_offset = (img_width - img_height) / 2.0

    v_abs = int(led_detection.v * img_width - v_offset)

    cv2.drawMarker(
        render_image,
        (u_abs, v_abs),
        palette.LIT,
        markerSize=round(MARKER_SIZE * scale),
        thickness=thickness,
    )

    return render_image


def set_cam_default(cam: Camera) -> None:

    logger.info("resetting cam to default")
    cam.reset()
    cam.eat()


# CAP_PROP_AUTO_EXPOSURE's "manual": DirectShow (Windows) takes 0. V4L2
# (Linux) takes 1, its V4L2_EXPOSURE_MANUAL, where 0 is refused and leaves the
# camera on auto; OpenCV before 4.2 wanted 0.25 there instead.
MANUAL_EXPOSURE = (0,)
V4L2_MANUAL_EXPOSURE = (1, 0.25)


def manual_exposure_modes(cam) -> tuple:
    """What to try, in turn, to turn auto exposure off on this camera."""
    try:
        backend = cam.device.getBackendName()
    except Exception:  # not a cv2 capture: a fake, or a file
        return MANUAL_EXPOSURE
    return V4L2_MANUAL_EXPOSURE if backend == "V4L2" else MANUAL_EXPOSURE


def set_cam_dark(
    cam: Camera, exposure_ms: float, focus: int = 0, gain: int = 0
) -> bool:
    """Scanning's picture, exposed for exposure_ms. focus None leaves
    autofocus on. False if the exposure couldn't be set."""
    logger.info("setting cam to dark mode")
    if focus is None:
        cam.set_autofocus(1, None)
    else:
        cam.set_autofocus(0, focus)
    for mode in manual_exposure_modes(cam):
        if cam.set_exposure_mode(mode) is not False:
            break
    cam.set_gain(gain)
    exposure_success = cam.set_exposure_ms(exposure_ms)
    if not exposure_success:
        logger.warning(
            f"failed to set exposure to {exposure_ms} ms, your camera might not support exposure control, "
            f"try darkening the scene and adjusting the threshold in Configure"
        )

    cam.eat()

    return exposure_success


def find_led(
    cam: Camera,
    threshold: int = 128,
    display: Optional[Callable] = None,
    reference: Optional[np.ndarray] = None,
) -> Optional[Spot]:
    """Read a frame and look for an LED in it; display gets the annotated frame.

    reference, a frame taken before the LED was lit, is subtracted first, so
    only light that is new counts: a window or a lamp already in the picture
    is ignored. Subtracting saturates at zero, so what got darker counts for
    nothing either (from Russ Garrett's dark frame subtraction, PR #63).
    """
    image = cam.read()
    if reference is not None and reference.shape == image.shape:
        image = cv2.subtract(image, reference)
    results = find_led_in_image(image, threshold)

    if display:
        display(draw_led_detections(image, results))

    return results
