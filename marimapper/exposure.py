"""Exposure in milliseconds, whatever the camera's driver counts it in.

OpenCV hands CAP_PROP_EXPOSURE to the operating system's camera API as it
is, and each counts differently:

- DirectShow and Media Foundation (Windows): a power of two in seconds,
  so -10 is 2^-10 s, about 1 ms
- V4L2 (Linux): units of 100 microseconds, so 10 is 1 ms
- AVFoundation (macOS): not settable from OpenCV at all (issue #51)

Projects keep milliseconds; the driver's number is worked out at the camera.
"""

import math
import sys
from typing import Optional

LOG2_SECONDS = "log2 seconds"
HUNDRED_MICROSECONDS = "100 us"

# a dim room's scan: short enough that only LEDs show
DEFAULT_MS = 1.0
# what a camera reports outside this is not an exposure worth starting from
SANE_MS = (0.01, 1000.0)

_BY_BACKEND = {
    "DSHOW": LOG2_SECONDS,
    "MSMF": LOG2_SECONDS,
    "V4L2": HUNDRED_MICROSECONDS,
    "AVFOUNDATION": None,
}


def units_for(backend: Optional[str], platform: Optional[str] = None) -> Optional[str]:
    """How this camera counts exposure, or None if it can't be set.

    By OpenCV's backend name where it says, otherwise by the platform: a
    capture opened through another backend still reaches the same driver.
    """
    if backend in _BY_BACKEND:
        return _BY_BACKEND[backend]

    platform = platform or sys.platform
    if platform == "win32":
        return LOG2_SECONDS
    if platform.startswith("linux"):
        return HUNDRED_MICROSECONDS
    return None


def to_driver(ms: float, units: str) -> int:
    """The driver's number for this many milliseconds, the nearest it takes."""
    if ms <= 0:
        raise ValueError(f"exposure must be more than 0 ms, not {ms}")
    if units == LOG2_SECONDS:
        return round(math.log2(ms / 1000))
    if units == HUNDRED_MICROSECONDS:
        return max(1, round(ms * 10))
    raise ValueError(f"no way to set exposure in {units!r}")


def to_ms(value: float, units: str) -> float:
    if units == LOG2_SECONDS:
        return 1000 * 2.0**value
    if units == HUNDRED_MICROSECONDS:
        return value / 10
    raise ValueError(f"no way to read exposure in {units!r}")


def starting_ms(value, units: Optional[str]) -> Optional[float]:
    """A camera's own exposure in milliseconds, if it reported a believable one."""
    if units is None or value is None:
        return None
    try:
        ms = to_ms(float(value), units)
    except (TypeError, ValueError, OverflowError):
        return None
    low, high = SANE_MS
    return round(ms, 3) if low <= ms < high else None


def parse_ms(text: str) -> Optional[float]:
    """The milliseconds typed, or None while it isn't a positive number yet."""
    try:
        ms = float(text.strip())
    except ValueError:
        return None
    return ms if ms > 0 and math.isfinite(ms) else None


def ms_text(ms: Optional[float]) -> str:
    """1.0 as "1", 0.25 as "0.25": no trailing zeros to type over."""
    if ms is None:
        return ""
    return f"{ms:.3f}".rstrip("0").rstrip(".")
