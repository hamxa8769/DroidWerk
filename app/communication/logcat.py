"""Stream the Android log (``adb logcat``) read-only, for live diagnostics.

``logcat`` only reads the device's log buffer; it changes nothing. DroidWerk runs it in the
``threadtime`` format, parses each line into a level/tag/message, and lets the UI filter by
level and text. Reading runs on a background thread; the process is injected so tests never
touch adb.
"""

from __future__ import annotations

import contextlib
import re
import subprocess
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.communication.platform_tools import validate_serial
from app.core.logging_config import get_logger

log = get_logger("logcat")

#: logcat priority letters, lowest to highest.
LEVELS: tuple[str, ...] = ("V", "D", "I", "W", "E", "F")
_LEVEL_RANK = {level: rank for rank, level in enumerate(LEVELS)}

_THREADTIME = re.compile(
    r"^(?P<date>\d\d-\d\d)\s+(?P<time>\d\d:\d\d:\d\d\.\d+)\s+"
    r"(?P<pid>\d+)\s+(?P<tid>\d+)\s+(?P<level>[VDIWEFS])\s+(?P<tag>.*?):\s?(?P<msg>.*)$"
)


@dataclass(frozen=True)
class LogLine:
    """One parsed logcat line."""

    level: str
    tag: str
    message: str
    raw: str

    def matches(self, min_level: str, text: str) -> bool:
        """True when this line is at least ``min_level`` and contains ``text`` (tag or message)."""
        if _LEVEL_RANK.get(self.level, 0) < _LEVEL_RANK.get(min_level, 0):
            return False
        if text:
            needle = text.lower()
            return needle in self.tag.lower() or needle in self.message.lower()
        return True


def parse_logcat_line(raw: str) -> LogLine:
    """Parse a ``threadtime`` logcat line; unrecognised lines become an info-level raw line."""
    match = _THREADTIME.match(raw.rstrip("\r\n"))
    if not match:
        return LogLine(level="I", tag="", message=raw.strip(), raw=raw.rstrip("\r\n"))
    level = match["level"]
    return LogLine(
        level="F" if level == "S" else level,  # "S"ilent is treated as fatal-level
        tag=match["tag"].strip(),
        message=match["msg"],
        raw=raw.rstrip("\r\n"),
    )


class _Process(Protocol):
    """The slice of ``subprocess.Popen`` the reader needs (so tests can fake it)."""

    stdout: object

    def poll(self) -> int | None: ...

    def terminate(self) -> None: ...


Spawn = Callable[[Sequence[str]], _Process]


def _spawn_logcat(args: Sequence[str]) -> _Process:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.Popen(  # type: ignore[return-value]
        list(args),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        creationflags=flags,
    )


class LogcatReader:
    """Stream ``adb -s <serial> logcat -v threadtime`` on a background thread.

    Args:
        adb_path: The adb executable.
        serial: Device serial (validated).
        spawn: Process spawner (injected in tests).
    """

    def __init__(self, adb_path: Path, serial: str, spawn: Spawn | None = None) -> None:
        validate_serial(serial)
        self._adb = str(adb_path)
        self._serial = serial
        self._spawn = spawn or _spawn_logcat
        self._proc: _Process | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    @property
    def running(self) -> bool:
        """True while the reader thread is active."""
        return self._thread is not None and self._thread.is_alive()

    def start(
        self, on_line: Callable[[LogLine], None], on_exit: Callable[[str | None], None]
    ) -> None:
        """Start streaming. ``on_line`` is called per line; ``on_exit`` once, with any error."""
        if self.running:
            return
        self._stop.clear()
        args = [self._adb, "-s", self._serial, "logcat", "-v", "threadtime"]
        try:
            self._proc = self._spawn(args)
        except (OSError, ValueError) as exc:
            on_exit(f"Could not start logcat: {exc}")
            return
        self._thread = threading.Thread(
            target=self._pump, args=(on_line, on_exit), name="logcat", daemon=True
        )
        self._thread.start()

    def _pump(
        self, on_line: Callable[[LogLine], None], on_exit: Callable[[str | None], None]
    ) -> None:
        error: str | None = None
        try:
            stdout = self._proc.stdout if self._proc else None
            if stdout is not None:
                for raw in stdout:  # type: ignore[attr-defined]
                    if self._stop.is_set():
                        break
                    on_line(parse_logcat_line(raw))
        except Exception as exc:  # never let the thread die silently
            error = str(exc)
            log.warning("logcat stream ended", extra={"ctx": {"error": error}})
        finally:
            on_exit(error)

    def stop(self) -> None:
        """Stop streaming and terminate the adb process."""
        self._stop.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            with contextlib.suppress(OSError, ValueError):
                proc.terminate()
        self._proc = None
