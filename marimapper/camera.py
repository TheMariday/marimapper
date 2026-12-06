from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

import cv2
import logging

from marimapper import exposure

logger = logging.getLogger(__name__)

NETWORK_SCHEMES = ("http://", "https://", "rtsp://", "rtmp://")
NETWORK_TIMEOUT_MS = 5000


def is_network_stream(device_id) -> bool:
    return isinstance(device_id, str) and device_id.lower().startswith(NETWORK_SCHEMES)


def parse_device(text: str):
    """
    Turns the value of --device into something Camera can open.

    - "0", "1", ...              a camera index, returned as an int
    - "http://...", "rtsp://..." a network video stream, returned unchanged
    """
    text = text.strip()

    if text.isdigit():
        return int(text)

    if is_network_stream(text) and urlsplit(text).hostname:
        return text

    raise ValueError(
        f"'{text}' is not a camera index or a stream URL like http://192.168.1.20:8080/video"
    )


def shrunk(image, size):
    """The frame no bigger than size (width, height), keeping its shape.

    Display only: both the camera thread's preview and the panel use it.
    """
    height, width = image.shape[:2]
    scale = min(1.0, size[0] / width, size[1] / height)
    if scale >= 1.0:
        return image
    fitted = (max(1, round(width * scale)), max(1, round(height * scale)))
    return cv2.resize(image, fitted, interpolation=cv2.INTER_AREA)


class CameraSettings:
    def __init__(self, camera):
        self.af_mode = camera.get_af_mode()
        self.focus = camera.get_focus()
        self.exposure_mode = camera.get_exposure_mode()
        self.exposure = camera.get_exposure()
        self.gain = camera.get_gain()

    def apply(self, camera):
        camera.set_autofocus(self.af_mode, self.focus)
        camera.set_exposure_mode(self.exposure_mode)
        camera.set_gain(self.gain)
        camera.set_exposure(self.exposure)


class Camera:
    def __init__(self, device_id, resolution=None, fourcc=None):
        logger.info(f"Connecting to device {device_id} ...")
        self.device_id = device_id

        if resolution is not None and (
            len(resolution) != 2 or any(value <= 0 for value in resolution)
        ):
            raise ValueError("Camera resolution must be a positive width and height")
        if fourcc is not None and len(fourcc) != 4:
            raise ValueError("Camera FourCC must contain four characters")
        if (resolution is not None or fourcc is not None) and not isinstance(
            device_id, int
        ):
            raise ValueError("Resolution and FourCC selection require a local webcam")

        network = is_network_stream(device_id)

        if network:
            # a second backend wouldn't fix an unreachable address, it would just double the wait
            if cv2.videoio_registry.hasBackend(cv2.CAP_FFMPEG):
                capture_methods = [cv2.CAP_FFMPEG]
            else:
                capture_methods = [cv2.CAP_ANY]
            # without a timeout an unreachable address can block for half a minute
            params = [
                cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,
                NETWORK_TIMEOUT_MS,
                cv2.CAP_PROP_READ_TIMEOUT_MSEC,
                NETWORK_TIMEOUT_MS,
            ]
        elif isinstance(device_id, (str, Path)):
            # Paths are used in tests, and if it tries and use stuff like cv2.CAP_DSHOW, things can get weird
            device_id = str(device_id)
            capture_methods = [cv2.CAP_ANY]
            params = []
        else:
            capture_methods = [cv2.CAP_DSHOW, cv2.CAP_V4L2, cv2.CAP_ANY]
            params = []

        for capture_method in capture_methods:
            self.device = cv2.VideoCapture(device_id, capture_method, params)
            if self.device.isOpened():
                logger.debug(
                    f"Connected to device {device_id} with capture method {capture_method}"
                )
                break

        if not self.device.isOpened():
            if network:
                raise RuntimeError(
                    f"Failed to connect to stream {device_id}. Check that the stream is running "
                    f"and that the URL opens in a web browser or a video player such as VLC"
                )
            raise RuntimeError(f"Failed to connect to camera {device_id}")

        if network:
            # a short buffer keeps the picture close to what the camera sees right now
            self.device.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            logger.info(
                "Network streams usually can't be controlled from here: if the image is too bright, "
                "lower the exposure on the camera or streaming software itself"
            )

        self.default_settings = CameraSettings(self)

        try:
            # Select the transport format before size. USB webcams may need MJPG
            # to deliver their higher resolutions over the available bandwidth.
            if fourcc is not None:
                if not self.device.set(
                    cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*fourcc)
                ):
                    raise RuntimeError(f"Camera rejected capture format {fourcc}")
            if resolution is not None:
                width, height = resolution
                self.device.set(cv2.CAP_PROP_FRAME_WIDTH, width)
                self.device.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
                # Drivers can accept a request but fall back to another size.
                # Check a real frame, rather than trusting property readback.
                frame = self.read()
                actual = frame.shape[1], frame.shape[0]
                if actual != tuple(resolution):
                    raise RuntimeError(
                        f"Requested camera resolution {width}x{height}, "
                        f"received {actual[0]}x{actual[1]}"
                    )
                logger.info("Camera capture resolution: %dx%d", *actual)
        except Exception:
            self.device.release()
            raise

    def reset(self):
        self.default_settings.apply(self)

    def get_af_mode(self):
        return int(self.device.get(cv2.CAP_PROP_AUTOFOCUS))

    def get_focus(self):
        return int(self.device.get(cv2.CAP_PROP_FOCUS))

    def get_exposure_mode(self):
        return int(self.device.get(cv2.CAP_PROP_AUTO_EXPOSURE))

    def get_exposure(self):
        # not rounded: Media Foundation can report a fraction of a step
        return float(self.device.get(cv2.CAP_PROP_EXPOSURE))

    def get_gain(self):
        return int(self.device.get(cv2.CAP_PROP_GAIN))

    def set_autofocus(self, mode, focus=0):

        logger.debug(f"Setting autofocus to mode {mode} with focus {focus}")

        if not self.device.set(cv2.CAP_PROP_AUTOFOCUS, mode):
            logger.info(f"Failed to set autofocus to {mode}")

        # None leaves focus to the camera, for autofocus
        if focus is not None and not self.device.set(cv2.CAP_PROP_FOCUS, focus):
            logger.info(f"Failed to set focus to {focus}")

    def set_exposure_mode(self, mode):

        logger.debug(f"Setting exposure to mode {mode}")

        if not self.device.set(cv2.CAP_PROP_AUTO_EXPOSURE, mode):
            logger.info(f"Failed to put camera into manual exposure mode {mode}")
            return False
        return True

    def set_gain(self, gain):

        logger.debug(f"Setting gain to {gain}")

        if not self.device.set(cv2.CAP_PROP_GAIN, gain):
            logger.info(f"failed to set camera gain to {gain}")

    def set_exposure(self, exposure: int) -> bool:
        """In the driver's own units: see marimapper.exposure."""

        logger.debug(f"Setting exposure to {exposure}")

        if not self.device.set(cv2.CAP_PROP_EXPOSURE, exposure):
            logger.info(f"Failed to set exposure to {exposure}")
            return False

        return True

    def backend_name(self) -> Optional[str]:
        try:
            return self.device.getBackendName()
        except Exception:  # not a cv2 capture
            return None

    def exposure_units(self) -> Optional[str]:
        """How this camera's driver counts exposure; None if it can't be set."""
        return exposure.units_for(self.backend_name())

    def set_exposure_ms(self, ms: float) -> bool:
        units = self.exposure_units()
        if units is None:
            logger.info("This camera's exposure can't be set from here")
            return False
        return self.set_exposure(exposure.to_driver(ms, units))

    def own_exposure_ms(self) -> Optional[float]:
        """The exposure the camera had when it was opened, in milliseconds,
        if it reported one worth starting from."""
        return exposure.starting_ms(
            self.default_settings.exposure, self.exposure_units()
        )

    def eat(self, count=30):
        for _ in range(count):
            self.read()

    def read(self):
        ret_val, image = self.device.read()
        if not ret_val:
            raise Exception("Failed to read image")

        return image
