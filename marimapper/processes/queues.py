"""The queues the capture threads talk through."""

import queue


class BaseQueue:
    def __init__(self, maxsize: int = 0):
        self._queue = queue.Queue(maxsize)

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


class EventQueue(BaseQueue):
    """What the camera thread says happened, in order: marimapper.events."""

    def put(self, event) -> None:
        self._queue.put(event)

    def get(self, timeout=None):
        return self._queue.get(timeout=timeout)
