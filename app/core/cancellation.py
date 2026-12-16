"""Cooperative cancellation shared by long-running services (hashing, copying, operations)."""

from __future__ import annotations

import threading
from collections.abc import Callable

#: ``progress(done, total)``. ``total`` may be 0 when unknown.
ProgressCallback = Callable[[int, int], None]


class OperationCancelledError(Exception):
    """Raised inside a service when its :class:`CancelToken` was triggered."""


class CancelToken:
    """Thread-safe flag a UI can set while a worker periodically checks it."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        """Request cancellation."""
        self._event.set()

    @property
    def cancelled(self) -> bool:
        """True once :meth:`cancel` was called."""
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        """Raise :class:`OperationCancelledError` if cancellation was requested."""
        if self._event.is_set():
            raise OperationCancelledError("Cancelled by user")
