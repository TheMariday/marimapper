"""The scan in flight, from Start Scan until it is kept or let go.

RUNNING     the sweep is under way; detections arrive one at a time
STOPPING    Stop was pressed; it ends after the LED in hand
UNDECIDED   it ended stopped, moved or cut short, and waits on Save or Discard

Only Scanning changes the stage (Scanning._stage_is), which keeps the
session's copy, MMState.scan_stage, in step with it.
"""

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from marimapper.ui import ranges, scans
from marimapper.ui import state
from marimapper.ui.state import Detection, Scan


class Stage(Enum):
    RUNNING = state.RUNNING
    STOPPING = state.STOPPING
    UNDECIDED = state.UNDECIDED


@dataclass
class Capture:
    view_id: int
    # when it was started: its name from the first LED on
    name: str
    # what is swept, clamped to the strip: not what was typed
    led_ids: list
    # the webcam's size and format, kept with the scan
    taken_at: str = ""
    started_at: float = field(default_factory=time.time)
    stage: Stage = Stage.RUNNING

    # every LED reached, found or not, in order
    reached: list = field(default_factory=list)
    detections: list = field(default_factory=list)

    # detections the last live reconstruction carried
    live_sent: int = 0
    # kept as it goes, for the strip and the image plane
    found_by_led: dict = field(default_factory=dict)
    found_points: list = field(default_factory=list)

    stopped: bool = False
    question: str = ""

    def detected(self, led_id: int, point: Optional[tuple]) -> None:
        """One LED dealt with: found at this point, or missed if None."""
        self.reached.append(led_id)
        self.found_by_led[led_id] = point is not None
        if point is not None:
            self.detections.append(Detection(led_id, point[0], point[1]))
            self.found_points.append((point[0], point[1]))

    def results(self) -> dict:
        """Every LED reached: True if found. The capture's own dict: don't change it."""
        return self.found_by_led

    def found(self) -> int:
        return len(self.detections)

    def lit(self) -> Optional[int]:
        """The LED lit now: the next to be reached, as the sweep goes in order."""
        if self.undecided or len(self.reached) >= len(self.led_ids):
            return None
        return self.led_ids[len(self.reached)]

    def points(self) -> list:
        """Where it saw its LEDs, as (u, v). The capture's own list: don't change it."""
        return self.found_points

    def leds_2d(self) -> list:
        return scans.detections_for(Scan(self.view_id, detections=self.detections))

    def progress(self, now: Optional[float] = None) -> tuple:
        """(reached, total, seconds so far)."""
        now = time.time() if now is None else now
        return len(self.reached), len(self.led_ids), now - self.started_at

    def has_news(self) -> bool:
        """Found something the last live reconstruction did not have."""
        return self.found() != self.live_sent

    def sent_live(self) -> None:
        self.live_sent = self.found()

    @property
    def stopping(self) -> bool:
        return self.stage is Stage.STOPPING

    @property
    def undecided(self) -> bool:
        return self.stage is Stage.UNDECIDED

    def holding(self, stopped: bool, question: str) -> None:
        """What to ask, and whether it was stopped part way. Not the stage:
        Scanning moves it to UNDECIDED alongside."""
        self.stopped = stopped
        self.question = question

    def as_scan(self, stopped: bool = False) -> Scan:
        """What it becomes once kept. Stopped part way, it records only what it reached."""
        swept = ranges.to_text(self.reached if stopped else self.led_ids)
        return Scan(
            view_id=self.view_id,
            label=self.name,
            scan_range=swept,
            detections=list(self.detections),
            taken_at=self.taken_at,
        )
