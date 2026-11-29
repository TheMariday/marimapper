import logging
import os
import sys

WEBSOCKET_LOGGER = "websockets.server"
EMPTY_CONNECTION = "did not receive a valid HTTP request"


class _EmptyConnectionsAreNotErrors(logging.Filter):
    """Drop the ERROR viser logs for an empty TCP connection (browsers and
    Windows open them speculatively); leave every other websocket error.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if "opening handshake failed" not in record.getMessage():
            return True

        error = record.exc_info[1] if record.exc_info else None
        if error is None or EMPTY_CONNECTION not in str(error):
            return True

        return logging.getLogger(WEBSOCKET_LOGGER).level == logging.DEBUG


def quieten_empty_websocket_connections() -> None:
    logger = logging.getLogger(WEBSOCKET_LOGGER)
    if not any(isinstance(f, _EmptyConnectionsAreNotErrors) for f in logger.filters):
        logger.addFilter(_EmptyConnectionsAreNotErrors())


class SupressLogging(object):
    def __enter__(self):
        self.outnull_file = open(os.devnull, "w")
        self.errnull_file = open(os.devnull, "w")

        self.old_stdout_fileno_undup = sys.stdout.fileno()
        self.old_stderr_fileno_undup = sys.stderr.fileno()

        self.old_stdout_fileno = os.dup(sys.stdout.fileno())
        self.old_stderr_fileno = os.dup(sys.stderr.fileno())

        self.old_stdout = sys.stdout
        self.old_stderr = sys.stderr

        os.dup2(self.outnull_file.fileno(), self.old_stdout_fileno_undup)
        os.dup2(self.errnull_file.fileno(), self.old_stderr_fileno_undup)

        sys.stdout = self.outnull_file
        sys.stderr = self.errnull_file
        return self

    def __exit__(self, *_):
        sys.stdout = self.old_stdout
        sys.stderr = self.old_stderr

        os.dup2(self.old_stdout_fileno, self.old_stdout_fileno_undup)
        os.dup2(self.old_stderr_fileno, self.old_stderr_fileno_undup)

        os.close(self.old_stdout_fileno)
        os.close(self.old_stderr_fileno)

        self.outnull_file.close()
        self.errnull_file.close()


class Same:
    """A cache key that is this very object, for things rebuilt rather than
    changed in place: a reconstruction, a kept scan.

    Equal only to a key for the same object, and holding it, so that while it
    is cached its id can't be handed to another object -- which an id() key
    alone allows, and then a new map looks already drawn.
    """

    __slots__ = ("obj",)

    def __init__(self, obj):
        self.obj = obj

    def __eq__(self, other) -> bool:
        return isinstance(other, Same) and other.obj is self.obj

    def __hash__(self) -> int:
        return id(self.obj)

    def __repr__(self) -> str:
        return f"Same({type(self.obj).__name__} at {id(self.obj):#x})"


def same_each(objects) -> tuple:
    """A key for each of these objects, in order."""
    return tuple(Same(obj) for obj in objects)
