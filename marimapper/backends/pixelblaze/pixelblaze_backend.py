import errno
import logging
import time
import warnings
import json
from ipaddress import IPv4Address

import requests

logger = logging.getLogger(__name__)

MAP_FILE = "pixelblaze_map.json"
# the pattern in marimapper.epe, as the Pixelblaze lists it
PATTERN = "marimapper"
# the client allows 4, which leaves too little to start the pattern in as well
CONNECT_SECONDS = 3.0
# for the Pixelblaze to answer, or to change pattern
ANSWER_SECONDS = 2.0
# a write to its flash can take 10
FILE_SECONDS = 12.0
LOST = "Lost the connection to the Pixelblaze"


def as_broken_pipe(call):
    """The client reconnects after a broken pipe, but retries for good after any
    other error, such as the one Windows gives a dead link. So all are that."""

    def called(*args, **options):
        try:
            return call(*args, **options)
        except OSError as failure:
            raise BrokenPipeError(errno.EPIPE, str(failure)) from failure

    return called


def client_class():
    """The pixelblaze client, imported when one is connected: it brings a
    JavaScript engine with it, which every start paid for otherwise."""
    # see https://github.com/TheMariday/marimapper/issues/78
    # why this is a UserWarning and not a DepreciationWarning is beyond me...
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning, module="py_mini_racer")
        import pixelblaze

    class Client(pixelblaze.Pixelblaze):
        default_open_timeout = CONNECT_SECONDS

        def _open(self):
            before = self.ws
            super()._open()
            if self.ws is not before:
                # everything it sends goes through this
                self.ws.send_frame = as_broken_pipe(self.ws.send_frame)

        # called before each send
        _connection_maint = as_broken_pipe(pixelblaze.Pixelblaze._connection_maint)

    return Client


def pixelblaze_axes(position) -> list:
    x, y, z = (float(axis) for axis in position)
    return [x, -z, y]


def middle(points: list) -> list:
    """Halfway between the lowest and highest of these on each axis."""
    return [(min(axis) + max(axis)) / 2 for axis in zip(*points, strict=True)]


def coordinates(positions: dict, led_count: int = 0) -> list:
    """Every LED's position, by LED id, for a strip this long.

    A pixelblaze reads the map by position, so the length is part of the
    answer: it has to run to the end of the strip, not to the last LED the
    reconstruction managed, or the ones past that are simply unmapped.
    One function for the file and the upload, so the two cannot differ.

    The ones never placed need a position anyway, so they go in the middle of
    the rest: a Pixelblaze scales the map to fit all of them, placed or not.
    """
    placed = {led_id: pixelblaze_axes(at) for led_id, at in positions.items()}
    reconstructed = max(placed) + 1 if placed else 0
    unplaced = middle(list(placed.values())) if placed else [0.0, 0.0, 0.0]

    return [
        placed.get(led_id, list(unplaced))
        for led_id in range(max(led_count, reconstructed))
    ]


class Backend:
    # saved in projects: never rename it
    name = "Pixelblaze"
    settings = [
        ("server", "Server", "4.3.2.1", "The Pixelblaze's IP address."),
    ]

    def __init__(self, server: str):
        server = server.strip()
        try:
            IPv4Address(server)  # the client takes no other kind
        except ValueError:
            raise RuntimeError(
                f"Pixelblaze backend failed to start as {server} is not a valid IP address"
            ) from None

        client = client_class()
        try:
            self.pb = client(server)
        except Exception as failure:
            raise ConnectionError(
                f"Could not reach a Pixelblaze at {server}. Is it on this network?"
            ) from failure

        self.running_on = None  # the connection the pattern was started on
        try:
            self.start_pattern()
        except Exception:
            self.close()
            raise

    def start_pattern(self) -> None:
        self.pb.setSendPreviewFrames(False)
        patterns = self.pb.getPatternList()
        if patterns is None:
            raise ConnectionError(
                "The Pixelblaze didn't list its patterns in time. Try connecting again"
            )
        found = [each for each, name in patterns.items() if name == PATTERN]
        if not found:
            raise RuntimeError(
                f"The Pixelblaze has no pattern called '{PATTERN}'. "
                "Have you uploaded marimapper.epe to your controller?"
            )
        # or a playlist moves on to its next pattern in the middle of a scan
        self.pb.pauseSequencer()
        self.pb.setActivePattern(found[0])
        # it may still say the old one for a moment
        if not self.config(
            "activeProgram",
            lambda it: it["activeProgram"].get("activeProgramId") == found[0],
        ):
            raise ConnectionError(
                f"The Pixelblaze didn't start the '{PATTERN}' pattern. Try connecting again"
            )
        self.running_on = self.pb.ws

    def config(self, key: str, wanted=lambda _config: True) -> dict | None:
        """The part of the Pixelblaze's settings with this key, once it's as
        wanted, or None if that takes too long. The client's own ways to ask
        never give up."""
        give_up = time.monotonic() + ANSWER_SECONDS
        while True:
            answer = self.pb.wsSendJson({"getConfig": True}, expectedResponse=key)
            if answer is not None:
                config = json.loads(answer)
                if wanted(config):
                    return config
            if time.monotonic() > give_up:
                return None
            time.sleep(0.05)

    def ready(self) -> None:
        """Connected, with the pattern running. A connection that was lost is
        made again, and the pattern with it: a reboot goes back to another one.
        The client may have reconnected by itself, which needs the same."""
        if self.pb.connected:
            try:
                self.pb._connection_maint()  # raises if the connection is gone
            except Exception:
                self.drop()
        self.pb._open()
        if self.pb.ws is not self.running_on:
            self.start_pattern()

    def drop(self) -> None:
        """Let go of a broken connection, without the wait for a goodbye."""
        self.pb.ws.shutdown()
        self.pb.connected = False

    def light(self, led_id: int | None) -> None:
        """The marimapper pattern lights pixel_to_light and nothing else."""
        if led_id is None:
            variables = {"turn_on": False}
        else:
            variables = {"pixel_to_light": led_id, "turn_on": True}
        try:
            self.ready()
            # not the client's setActiveVariables: that can retry for good, then
            # send this however late it is
            self.pb.ws.send(json.dumps({"setVars": variables}))
        except Exception as failure:
            self.drop()
            raise ConnectionError(LOST) from failure

    def close(self) -> None:
        self.pb._close()

    def upload_map(self, positions: dict) -> None:
        """Send the map to the controller, padded to the strip it reports."""
        try:
            self.ready()
            config = self.config("pixelCount")
            if config is None:
                raise ConnectionError("It stopped answering")
        except Exception as failure:
            self.drop()
            raise ConnectionError(LOST) from failure
        # or the client asks for it, for good
        self.pb.latestVersion = config["ver"]
        pixel_count = config["pixelCount"]
        logger.info(f"Pixelblaze reports {pixel_count} pixels")
        self.set_map_coordinates(coordinates(positions, pixel_count))

    @staticmethod
    def download_map(positions: dict) -> tuple:
        """The map as a file to paste into the Pixelblaze's mapper tab: it runs
        to the last LED placed, as there's no controller to ask how long the strip is."""
        return MAP_FILE, json.dumps(coordinates(positions)).encode()

    def set_map_coordinates(self, pixelmap: list) -> None:
        """What the client's setMapCoordinates does, but that doesn't say
        whether the Pixelblaze took the map."""
        # the map is sent already scaled, so this has to match the fit saved below
        fill = self.pb.mapperFits.Fill
        data = self.pb.createMapData(pixelmap, mapperFit=fill)

        try:
            taken = self.pb.wsSendBinary(
                self.pb.messageTypes.putPixelMap, data, expectedResponse="ack"
            )
        except Exception as failure:
            self.drop()
            raise ConnectionError(LOST) from failure
        if taken is None:
            raise RuntimeError("The Pixelblaze didn't confirm that it got the map.")

        # kept only once it's confirmed, or a reboot would bring in a failed one
        try:
            self.put_file("/pixelmap.txt", str(pixelmap))
            self.put_file("/pixelmap.dat", data)
        except requests.RequestException as failure:
            raise RuntimeError(
                "The Pixelblaze is using the map, but couldn't save it, "
                "so it may be gone after a restart."
            ) from failure
        self.pb.wsSendJson({"savePixelMap": True})
        self.pb.wsSendJson({"mapperFit": int(fill), "save": True})

    def put_file(self, name: str, contents) -> None:
        """The client's putFile, but that waits for good."""
        requests.post(
            self.pb.getUrl("edit"),
            files={"data": (name, contents)},
            timeout=FILE_SECONDS,
        ).raise_for_status()
