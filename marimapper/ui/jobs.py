"""Runs slow work off the loop, one job at a time per device.

Results come back to the loop, which alone writes the state. The camera
and the LED backend are separate lanes: one need not wait for the other.
"""

import queue
import threading
from typing import Callable, Optional

# long enough for cv2 to give up on all three of its capture backends
WAIT_SECONDS = 30.0

CAMERA = "camera"
BACKEND = "backend"

# what each job is called: shown while it runs, and what the session's busy
# flags are read from (MarimapperUI.settle)
OPENING_CAMERA = "Opening the camera"
CLOSING_CAMERA = "Closing the camera"
CONNECTING = "Connecting"
DISCONNECTING = "Disconnecting"
UPLOADING_MAP = "Uploading the map"


class Busy(RuntimeError):
    """Something slow is already running."""


class Jobs:
    def __init__(self):
        self._finished: queue.Queue = queue.Queue()
        self._running: dict = {}  # lane -> what is going on in it
        self._threads: dict = {}  # lane -> the thread doing it

    @property
    def running(self) -> Optional[str]:
        return next(iter(self._running.values()), None)

    def running_in(self, lane: str) -> Optional[str]:
        return self._running.get(lane)

    def busy(self, lane: Optional[str] = None) -> bool:
        """Whether this lane is occupied, or any is."""
        return bool(self._running) if lane is None else lane in self._running

    def start(
        self, name: str, work: Callable, then: Callable, lane: str = CAMERA
    ) -> None:
        """Run work() off the loop, then then(result, error) on it.

        Exactly one of result and error is None. Raises Busy if the lane is taken.
        """
        if self.busy(lane):
            raise Busy(f"{self._running[lane]} is still going")

        self._running[lane] = name

        def run():
            try:
                self._finished.put((lane, then, work(), None))
            except Exception as error:  # noqa: BLE001 - reported, not swallowed
                self._finished.put((lane, then, None, error))

        self._threads[lane] = threading.Thread(target=run, name=name, daemon=True)
        self._threads[lane].start()

    def wait(self, timeout: float = WAIT_SECONDS) -> bool:
        """Block until whatever is running has finished: two cv2 opens at once crash."""
        done = True

        for thread in list(self._threads.values()):
            thread.join(timeout=timeout)
            done = done and not thread.is_alive()

        return done

    def collect(self) -> list:
        """Whatever finished since the last call, as (then, result, error)."""
        finished = []

        while True:
            try:
                lane, then, result, error = self._finished.get_nowait()
            except queue.Empty:
                break
            self._running.pop(lane, None)
            finished.append((then, result, error))

        return finished
