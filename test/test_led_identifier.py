import pytest

from marimapper import palette
import cv2
import numpy as np

from marimapper.detector import (
    contour_brightness,
    draw_led_detections,
    find_led_in_image,
)
from marimapper.camera import Camera
from utils import get_test_dir


def test_basic_image_loading():

    mock_camera = Camera(
        get_test_dir("MariMapper-Test-Data/9_point_box/cam_0/capture_0000.png")
    )

    detection = find_led_in_image(mock_camera.read())
    assert detection.u() == pytest.approx(0.40294844632768356)
    assert detection.v() == pytest.approx(0.40294844632768356)


def test_none_found():

    mock_camera = Camera(
        get_test_dir("MariMapper-Test-Data/9_point_box/cam_0/capture_%04d.png")
    )

    for frame_id in range(24):
        frame = mock_camera.read()
        if frame_id in [7, 15, 23]:
            led_detection = find_led_in_image(frame)
            assert led_detection is None


def test_draw_results():

    mock_camera = Camera(
        get_test_dir("MariMapper-Test-Data/9_point_box/cam_0/capture_%04d.png")
    )
    frame = mock_camera.read()
    led_detection = find_led_in_image(frame)
    draw_led_detections(frame, led_detection)


@pytest.mark.parametrize("width,height", [(640, 480), (1920, 1080), (3840, 2160)])
def test_detection_coordinates_preserve_geometry_at_capture_resolution(width, height):
    # Both axes use image width, with vertical padding to a square. Changing
    # capture size must not stretch a widescreen map or change this convention.
    image = np.zeros((height, width, 3), dtype=np.uint8)
    center = (width // 3, height // 4)
    cv2.circle(image, center, 8, (255, 255, 255), -1)
    point = find_led_in_image(image)
    assert point.u() == pytest.approx(center[0] / width)
    assert point.v() == pytest.approx((center[1] + (width - height) / 2) / width)

    rendered = draw_led_detections(image, point)
    # The preview marker must land on the same sensor pixel as the detection.
    assert tuple(rendered[center[1], center[0]]) == palette.LIT


@pytest.mark.parametrize("width,height", [(1920, 1080), (3840, 2160)])
def test_the_crosshair_survives_being_shrunk_to_the_preview(width, height):
    """Drawn one pixel wide on the full frame, it all but vanished once shrunk."""
    from marimapper.camera import shrunk

    image = np.zeros((height, width, 3), dtype=np.uint8)
    cv2.circle(image, (width // 2, height // 2), 8, (255, 255, 255), -1)
    point = find_led_in_image(image)

    preview = shrunk(draw_led_detections(image, point), (640, 480))

    # pure green, as strong as drawn at the preview's own size
    assert preview[:, :, 1].max() >= 200


# ------------------------------------------- an LED beside its own reflection


def test_the_most_light_wins_not_the_brightest_pixel():
    """Issue #66: a reflection's peak can outshine the LED it comes from, so
    each blob is judged by all the light in it. Bench step F7."""
    image = np.zeros((240, 320, 3), dtype=np.uint8)
    cv2.circle(image, (80, 120), 10, (180, 180, 180), -1)  # the LED: wide, dimmer
    image[60:62, 250:252] = 255  # a glint: tiny, as bright as it gets

    point = find_led_in_image(image)

    assert point.u() == pytest.approx(80 / 320, abs=0.01)


def full_frame_brightness(image, contour):
    """V3's measure: the contour masked over the whole frame."""
    mask = np.zeros(image.shape, dtype=np.uint8)
    cv2.drawContours(mask, [contour], -1, 255, -1)
    return cv2.sumElems(cv2.bitwise_and(image, image, mask=mask))


def test_a_blob_is_measured_without_its_neighbours_light():
    """V4 measures each blob inside its own bounding box. A bright blob sitting
    inside another's box, but outside its outline, must not be counted."""
    image = np.zeros((120, 120), dtype=np.uint8)
    image[10:100, 10:30] = 150  # an L: its box takes in the empty corner
    image[80:100, 30:100] = 150
    image[20:50, 60:90] = 255  # something else bright, in that corner

    _, thresh = cv2.threshold(image, 128, 255, cv2.THRESH_TOZERO)
    contours, _ = cv2.findContours(thresh, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)

    assert len(contours) == 2
    for contour in contours:
        assert contour_brightness(image, contour) == full_frame_brightness(
            image, contour
        )
