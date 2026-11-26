"""Work the loop owes, queued from viser's threads.

A queued call is a partial, so it keeps the method it will make: for logs,
for tests, and for which calls want the camera.
"""

from functools import partial, wraps
from queue import Empty, Queue

MARKER = "needs_the_camera"


def needs_the_camera(method):
    """Mark work that can't start while something else is using the camera."""
    setattr(method, MARKER, True)
    return method


def wants_the_camera(call) -> bool:
    return getattr(getattr(call, "func", None), MARKER, False)


def describe(call) -> str:
    return getattr(getattr(call, "func", call), "__name__", repr(call))


def from_a_person(handler):
    """Run a widget callback only when a person caused it, not our own writes."""

    @wraps(handler)
    def wrapped(*args):
        if not args[-1].client:
            return None
        return handler(*args)

    return wrapped


class CommandQueue:

    def __init__(self):
        self._queue: Queue = Queue()

    def later(self, method, *args, **kwargs) -> None:
        """Ask the loop to make this call. Returns at once, from any thread."""
        self._queue.put(partial(method, *args, **kwargs))

    def put(self, call) -> None:
        self._queue.put(call)

    def drain(self) -> list:
        calls = []
        while True:
            try:
                calls.append(self._queue.get_nowait())
            except Empty:
                return calls
