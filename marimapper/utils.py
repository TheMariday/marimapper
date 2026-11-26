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
