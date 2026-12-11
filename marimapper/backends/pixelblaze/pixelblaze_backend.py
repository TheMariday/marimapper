import logging
import warnings
import json
from ipaddress import ip_address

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


def pixelblaze_axes(position) -> list:
    x, y, z = (float(axis) for axis in position)
    return [x, -z, y]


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
            pixelblaze_axes(positions[led_id])
            if led_id in positions
            else list(UNPLACED_COORDINATE)
        )
        for led_id in range(max(led_count, reconstructed))
    ]


class Backend:
    # saved in projects: never rename it
    name = "Pixelblaze"
    settings = [
        ("server", "Server", "4.3.2.1", "The Pixelblaze's IP address."),
    ]

    def __init__(self, server: str):

        try:
            ip_address(server)
        except ValueError:
            raise RuntimeError(
                f"Pixelblaze backend failed to start due as {server} is not a valid IP address"
            ) from None

        self.pb = client_class()(server)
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

    def light(self, led_id: int | None) -> None:
        """The marimapper pattern lights pixel_to_light and nothing else."""
        if led_id is None:
            self.pb.setActiveVariables({"turn_on": False})
        else:
            self.pb.setActiveVariables({"pixel_to_light": led_id, "turn_on": True})

    def upload_map(self, positions: dict) -> None:
        """Send the map to the controller, padded to the strip it reports."""
        pixel_count = self.pb.getPixelCount()
        logger.info(f"Pixelblaze reports {pixel_count} pixels")
        self.set_map_coordinates(coordinates(positions, pixel_count))

    @staticmethod
    def download_map(positions: dict) -> tuple:
        """The map as a file to paste into the Pixelblaze's mapper tab: it runs
        to the last LED placed, as there's no controller to ask how long the strip is."""
        return MAP_FILE, json.dumps(coordinates(positions)).encode()

    def set_map_coordinates(self, pixelmap: list):
        result = self.pb.setMapCoordinates(pixelmap)
        if result is False:
            raise RuntimeError("Pixelblaze backend failed to upload map coordinates.")
        self.pb.wsSendJson({"mapperFit": 0})
