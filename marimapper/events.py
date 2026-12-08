"""What crosses the seam between the UI and the capture pipeline.

The camera thread puts these on its queue as they happen; the pipeline adds
its own (a backend found dead, a reconstruction landing) and poll() hands
them all to the loop.
"""

from dataclasses import dataclass
from typing import Optional, Union


class PipelineError(RuntimeError):
    """The pipeline could not be started, with a reason worth showing a user."""


@dataclass
class CameraSpec:
    device: int | str  # an index, or a network stream's address
    # milliseconds; None starts from the camera's own when it opens
    exposure_ms: float | None = None
    threshold: int = 128
    # part of the spec, so a reopened camera comes back the way it went
    dark: bool = False
    # a webcam's (width, height) and format; None leaves it to the camera
    resolution: tuple | None = None
    fourcc: str | None = None
    # the scanning picture's focus (None: autofocus) and gain
    focus: int | None = 0
    gain: int = 0
    # subtract a picture taken before each LED lights: only new light counts
    ignore_steady_lights: bool = False


@dataclass
class Frame:
    jpeg: bytes


@dataclass
class Detected:
    """One LED of a scan dealt with. A hit carries where it was seen, normalised."""

    led_id: int
    found: bool
    view_id: int = -1
    point: Optional[tuple] = None


@dataclass
class ScanFinished:
    view_id: int
    kept: bool  # False when discarded, because it found nothing
    stopped: bool = False
    moved: bool = False
    # moved: how far, as a share of the picture's width; None when the LED it
    # was checked against could not be found again
    moved_by: float | None = 0.0

    def needs_asking(self) -> bool:
        """Found something, but whether it is worth keeping is not ours to say."""
        return self.kept and (self.stopped or self.moved)


@dataclass
class Reconstructed:
    leds_3d: list


@dataclass
class CameraLost:
    message: str


@dataclass
class ReconstructFailed:
    """A reconstruction raised, or its process died. The last map stands."""

    message: str


@dataclass
class PipelineStopped:
    message: str


# what a scan that fails its first look says
SOMETHING_LIT = (
    "An LED was visible before the scan started. Turn the LEDs off, "
    "or raise the detection threshold."
)


@dataclass
class ScanFailed:
    message: str = SOMETHING_LIT


Event = Union[
    Frame,
    Detected,
    ScanFinished,
    ScanFailed,
    Reconstructed,
    ReconstructFailed,
    CameraLost,
    PipelineStopped,
]
