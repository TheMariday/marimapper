import logging
import warnings
import json
from ipaddress import ip_address
from functools import partial

logger = logging.getLogger(__name__)

MAP_FILE = "pixelblaze_map.json"
# A pixelblaze map has a slot for every LED on the strip, so the ones that
# were never placed need a coordinate anyway.
UNPLACED_COORDINATE = [0.0, 0.0, 0.0]


def client_class():
    """The pixelblaze client, imported when one is connected: it brings a
    JavaScript engine with it, which every start paid for otherwise."""
    # see https://github.com/TheMariday/marimapper/issues/78
    # why this is a UserWarning and not a DepreciationWarning is beyond me...
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning, module="py_mini_racer")
        import pixelblaze

    return pixelblaze.Pixelblaze


def factory(server):
    return partial(Backend, server)


def coordinates(positions: dict, led_count: int = 0) -> list:
    """Every LED's position, by LED id, for a strip this long.

    A pixelblaze reads the map by position, so the length is part of the
    answer: it has to run to the end of the strip, not to the last LED the
    reconstruction managed, or the ones past that are simply unmapped.
    One function for the file and the upload, so the two cannot differ.
    """
    reconstructed = max(positions) + 1 if positions else 0

    return [
        (
            # json cannot write the numpy scalars a position is made of
            [float(axis) for axis in positions[led_id]]
            if led_id in positions
            else list(UNPLACED_COORDINATE)
        )
        for led_id in range(max(led_count, reconstructed))
    ]


class Backend:
    def __init__(self, pixelblaze_ip: str):

        try:
            ip_address(pixelblaze_ip)
        except ValueError:
            raise RuntimeError(
                f"Pixelblaze backend failed to start due as {pixelblaze_ip} is not a valid IP address"
            ) from None

        self.pb = client_class()(pixelblaze_ip)
        try:
            self.pb.setActivePatternByName(
                "marimapper"
            )  # Need to install marimapper.js to your pixelblaze
        except TypeError as e:
            if "'NoneType' has no len()" in str(e):
                raise RuntimeError(
                    "Pixelblaze may have failed to find the effect 'marimapper'. "
                    "Have you uploaded marimapper.epe to your controller?"
                ) from e
            else:
                raise e

    def get_led_count(self):
        pixel_count = self.pb.getPixelCount()
        logger.info(f"Pixelblaze reports {pixel_count} pixels")
        return pixel_count

    def set_led(self, led_index: int, on: bool):
        self.pb.setActiveVariables({"pixel_to_light": led_index, "turn_on": on})

    def upload_map(self, positions: dict) -> None:
        """Send the map to the controller, padded to the strip it reports."""
        self.set_map_coordinates(coordinates(positions, self.get_led_count()))

    @staticmethod
    def download_map(positions: dict, led_count: int) -> tuple:
        """The map as a file to paste into the Pixelblaze's mapper tab."""
        return MAP_FILE, json.dumps(coordinates(positions, led_count)).encode()

    def set_map_coordinates(self, pixelmap: list):
        result = self.pb.setMapCoordinates(pixelmap)
        if result is False:
            raise RuntimeError("Pixelblaze Backend failed to upload map coordinates.")
        self.pb.wsSendJson({"mapperFit": 0})
