"""Qt glue: run blocking service calls off the UI thread and forward log records."""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal


class _Signals(QObject):
    finished = Signal(object)
    failed = Signal(str)


class _Task(QRunnable):
    def __init__(self, fn: Callable[[], Any], signals: _Signals) -> None:
        super().__init__()
        self._fn = fn
        self._signals = signals

    def run(self) -> None:
        try:
            result = self._fn()
        except Exception as exc:  # surface any failure to the UI instead of losing it
            logging.getLogger("droidwerk.ui").exception("Background task failed")
            self._emit(self._signals.failed, str(exc))
        else:
            self._emit(self._signals.finished, result)

    @staticmethod
    def _emit(signal: Any, value: object) -> None:
        # The receiver may be destroyed while the task ran (window closed): drop the result.
        with contextlib.suppress(RuntimeError):
            signal.emit(value)


class BackgroundRunner(QObject):
    """Run one callable at a time on the global thread pool.

    ``finished(result)`` / ``failed(message)`` are delivered on the UI thread. A new request
    while one is running is ignored, so slow USB queries can never pile up.
    """

    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._busy = False
        self._signals = _Signals()
        self._signals.finished.connect(self._on_finished)
        self._signals.failed.connect(self._on_failed)

    @property
    def busy(self) -> bool:
        """True while a task is running."""
        return self._busy

    def submit(self, fn: Callable[[], Any]) -> bool:
        """Start ``fn`` unless a task is already running. Returns whether it started."""
        if self._busy:
            return False
        self._busy = True
        QThreadPool.globalInstance().start(_Task(fn, self._signals))
        return True

    def _on_finished(self, result: object) -> None:
        self._busy = False
        self.finished.emit(result)

    def _on_failed(self, message: str) -> None:
        self._busy = False
        self.failed.emit(message)


class QtLogBridge(QObject):
    """Signal source for :class:`QtLogHandler` (log records may come from any thread)."""

    record = Signal(str, str)  # level name, formatted text


class QtLogHandler(logging.Handler):
    """Logging handler that forwards formatted records to the UI through a Qt signal."""

    def __init__(self) -> None:
        super().__init__()
        self.bridge = QtLogBridge()

    def emit(self, record: logging.LogRecord) -> None:
        """Format and forward; never raise from logging."""
        try:
            self.bridge.record.emit(record.levelname, self.format(record))
        except Exception:
            self.handleError(record)
