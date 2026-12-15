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


class _ProgressSignals(QObject):
    progress = Signal(int, int)
    finished = Signal(object)
    failed = Signal(str)
    cancelled = Signal()


class ProgressRunner(QObject):
    """Run one cancellable task that reports progress.

    The callable receives ``(progress, cancel)`` where ``progress(done, total)`` may be called
    from the worker thread and ``cancel`` is a :class:`~app.core.cancellation.CancelToken`.
    """

    progress = Signal(int, int)
    finished = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._signals = _ProgressSignals()
        self._signals.progress.connect(self.progress.emit)
        self._signals.finished.connect(self._done(self.finished))
        self._signals.failed.connect(self._done(self.failed))
        self._signals.cancelled.connect(self._done(self.cancelled))
        self._token: Any = None

    @property
    def busy(self) -> bool:
        """True while a task runs."""
        return self._token is not None

    def _done(self, signal: Any) -> Callable[..., None]:
        def handler(*args: object) -> None:
            self._token = None
            signal.emit(*args)

        return handler

    def cancel(self) -> None:
        """Ask the running task to stop."""
        if self._token is not None:
            self._token.cancel()

    def submit(self, fn: Callable[[Any, Any], Any]) -> bool:
        """Start ``fn(progress, cancel)`` unless a task is already running."""
        from app.core.cancellation import CancelToken, OperationCancelledError

        if self._token is not None:
            return False
        token = CancelToken()
        self._token = token
        signals = self._signals

        class _Run(QRunnable):
            def run(self) -> None:
                def report(done: int, total: int) -> None:
                    with contextlib.suppress(RuntimeError):
                        # Scale to int range for Qt signals (files can exceed 2 GiB).
                        scale = max(1, total // 1_000_000_000 + 1)
                        signals.progress.emit(done // scale, total // scale)

                try:
                    result = fn(report, token)
                except OperationCancelledError:
                    with contextlib.suppress(RuntimeError):
                        signals.cancelled.emit()
                except Exception as exc:
                    logging.getLogger("droidwerk.ui").warning("Task failed: %s", exc)
                    with contextlib.suppress(RuntimeError):
                        signals.failed.emit(str(exc))
                else:
                    with contextlib.suppress(RuntimeError):
                        signals.finished.emit(result)

        QThreadPool.globalInstance().start(_Run())
        return True
