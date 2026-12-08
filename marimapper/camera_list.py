"""The cameras plugged in right now, by name, without opening any.

Listed through the capture API Camera opens with first, so the indexes match.
"""

import logging
import sys
from threading import Event, Thread

import cv2
from cv2_enumerate_cameras import enumerate_cameras

logger = logging.getLogger(__name__)

# platform -> the capture API whose numbering Camera opens by
CAPTURE_API = {
    "win32": cv2.CAP_DSHOW,
    "linux": cv2.CAP_V4L2,
    "darwin": cv2.CAP_AVFOUNDATION,
}

POLL_SECONDS = 2.0


def capture_api() -> int:
    for platform, api in CAPTURE_API.items():
        if sys.platform.startswith(platform):
            return api
    return cv2.CAP_ANY


def list_cameras() -> tuple:
    try:
        found = enumerate_cameras(capture_api())
    except Exception:  # a platform the library cannot ask is no cameras
        logger.debug("could not list cameras", exc_info=True)
        return ()
    return tuple(sorted({(camera.index, camera.name) for camera in found}))


class CameraWatcher(Thread):
    """Keeps `cameras` up to date every POLL_SECONDS, unless paused (mid-scan)."""

    def __init__(self, lister=list_cameras, seconds: float = POLL_SECONDS):
        super().__init__(daemon=True)
        self._lister = lister
        self._seconds = seconds
        # not _stop: that is Thread's own, which Python calls after a fork
        self._stopping = Event()
        self.paused = False
        self.cameras: tuple = tuple(lister())

    def run(self):
        while not self._stopping.wait(self._seconds):
            if not self.paused:
                # one assignment of a whole tuple: the loop never sees half
                self.cameras = tuple(self._lister())

    def stop(self):
        self._stopping.set()
