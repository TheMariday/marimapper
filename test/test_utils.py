"""The log filter that keeps empty websocket connections out of the log."""

import logging

from marimapper.utils import (
    EMPTY_CONNECTION,
    WEBSOCKET_LOGGER,
    _EmptyConnectionsAreNotErrors,
    quieten_empty_websocket_connections,
)


def record(message, error=None):
    exc_info = (type(error), error, None) if error else None
    return logging.LogRecord(
        WEBSOCKET_LOGGER, logging.ERROR, __file__, 1, message, None, exc_info
    )


def test_an_empty_connection_is_not_logged():
    quiet = _EmptyConnectionsAreNotErrors()

    assert not quiet.filter(
        record("opening handshake failed", ValueError(EMPTY_CONNECTION))
    )


def test_any_other_handshake_failure_still_is():
    quiet = _EmptyConnectionsAreNotErrors()

    assert quiet.filter(record("opening handshake failed", ValueError("bad header")))
    assert quiet.filter(record("opening handshake failed"))


def test_any_other_websocket_error_still_is():
    assert _EmptyConnectionsAreNotErrors().filter(record("connection closed"))


def test_debug_logging_shows_them_after_all():
    logger = logging.getLogger(WEBSOCKET_LOGGER)
    before = logger.level
    logger.setLevel(logging.DEBUG)
    try:
        assert _EmptyConnectionsAreNotErrors().filter(
            record("opening handshake failed", ValueError(EMPTY_CONNECTION))
        )
    finally:
        logger.setLevel(before)


def test_quietening_twice_adds_the_filter_once():
    logger = logging.getLogger(WEBSOCKET_LOGGER)
    quieten_empty_websocket_connections()
    quieten_empty_websocket_connections()

    filters = [
        f for f in logger.filters if isinstance(f, _EmptyConnectionsAreNotErrors)
    ]
    assert len(filters) == 1
