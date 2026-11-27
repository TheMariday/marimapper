"""The queues the capture parts talk through.

Threads use queue.Queue; only the reconstruction, a process, pickles.
"""

import queue
from dataclasses import dataclass
from enum import Enum
from multiprocessing import Queue as ProcessQueue
from typing import Any, Union

from marimapper.led import LED2D, LED3D


class DetectionControlEnum(Enum):
    DETECT = 0
    SKIP = 1
    FAIL = 2
    DONE = 3
    DELETE = 4
    # found something, but did not finish cleanly: whoever is scanning is asked
    STOPPED = 5  # stopped part way
    MOVED = 6  # the camera moved during it
    LOST = 7  # the camera stopped answering: unplugged, or a stream that ended
    # the backend did not do what a scan asked in time
    UNANSWERED = 8


@dataclass
class Moved:
    """What MOVED carries: the scan, and how far its first LED found had moved
    when it was seen again, as a share of the picture's width."""

    view_id: int
    distance: float


class BaseQueue:
    def __init__(self, maxsize: int = 0, across_processes: bool = False):
        maker = ProcessQueue if across_processes else queue.Queue
        self._queue = maker(maxsize)

    def empty(self) -> bool:
        return self._queue.empty()

    def drain(self) -> list:
        """Everything waiting, never blocking: empty() then get() can wait
        for good when another thread takes the last item in between."""
        taken = []
        while True:
            try:
                taken.append(self._queue.get_nowait())
            except queue.Empty:
                return taken

    def let_go_on_exit(self) -> None:
        """Let this process end without waiting for the queue to be read.

        A process queue otherwise holds Python open at exit until everything
        put in it is read, and once its reader has stopped nobody will.
        """
        cancel = getattr(self._queue, "cancel_join_thread", None)
        if cancel is not None:
            cancel()


class FrameQueue(BaseQueue):
    """Latest frame wins: the preview only wants the newest."""

    def __init__(self):
        super().__init__(maxsize=1)

    def put(self, frame: bytes) -> None:
        try:
            self._queue.put_nowait(frame)
        except queue.Full:
            pass

    def get(self, timeout=None) -> bytes:
        return self._queue.get(timeout=timeout)


class Queue2D(BaseQueue):
    def put(
        self, control: DetectionControlEnum, data: Union[LED2D, Moved, int, str, None]
    ) -> None:
        self._queue.put((control, data))

    def get(self, timeout=None) -> tuple[DetectionControlEnum, Any]:
        return self._queue.get(timeout=timeout)


@dataclass
class ReconstructRequest:
    leds_2d: list
    interpolation_max_fill: int = 5
    interpolation_max_error: float = 0.2


class QueueReconstruct(BaseQueue):
    def __init__(self):
        super().__init__(across_processes=True)

    def put(self, request: ReconstructRequest) -> None:
        self._queue.put(request)

    def get(self, timeout=None) -> ReconstructRequest:
        return self._queue.get(timeout=timeout)


@dataclass
class ReconstructFailure:
    """Sent instead of a map when a reconstruction raised: every request is answered."""

    message: str


class Queue3D(BaseQueue):
    def __init__(self):
        super().__init__(across_processes=True)

    def put(self, result: Union[list[LED3D], ReconstructFailure]) -> None:
        self._queue.put(result)

    def get(self, timeout=None) -> Union[list[LED3D], ReconstructFailure]:
        return self._queue.get(timeout=timeout)
