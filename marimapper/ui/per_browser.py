"""A dialog, and the browsers it is up in."""

from typing import Callable, Optional


class PerBrowser:
    def __init__(self, limit: Optional[int] = None):
        """limit: how many browsers may have it up at once. None is no limit."""
        self._limit = limit
        self._open: dict = {}  # browser -> the modal it was shown

    @staticmethod
    def _key(client):
        return getattr(client, "client_id", client)

    def show(self, client, build: Callable) -> bool:
        """Put it up in this browser via build(client) -> modal, once. True if it went."""
        if client is None:
            return False  # our own writes have no browser
        if self._key(client) in self._open:
            return False
        if self._limit is not None and len(self._open) >= self._limit:
            return False

        self._open[self._key(client)] = build(client)
        return True

    def shown_in(self, client) -> bool:
        return client is not None and self._key(client) in self._open

    def any(self) -> bool:
        return bool(self._open)

    def gone(self, client) -> bool:
        """A browser has left, taking its modal with it. True if it had one."""
        return self._open.pop(self._key(client), None) is not None

    def close_all(self) -> None:
        for modal in self._open.values():
            try:
                modal.close()
            except Exception:  # its browser has gone, and the modal with it
                pass
        self._open = {}
