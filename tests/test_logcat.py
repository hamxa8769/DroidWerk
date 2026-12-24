"""logcat parsing, filtering and the streaming reader (no real adb)."""

from __future__ import annotations

from pathlib import Path

from app.communication.logcat import LogcatReader, parse_logcat_line

ADB = Path("C:/pt/adb.exe")

THREADTIME = "10-25 14:30:00.123  1234  1256 W ActivityManager: Slow operation"


def test_parse_threadtime_line() -> None:
    line = parse_logcat_line(THREADTIME)
    assert line.level == "W"
    assert line.tag == "ActivityManager"
    assert line.message == "Slow operation"


def test_parse_unrecognised_line_is_info() -> None:
    line = parse_logcat_line("--------- beginning of main")
    assert line.level == "I"
    assert line.message == "--------- beginning of main"


def test_matches_level_and_text() -> None:
    line = parse_logcat_line(THREADTIME)
    assert line.matches("I", "")  # W >= I
    assert not line.matches("E", "")  # W < E
    assert line.matches("I", "activitymanager")  # case-insensitive tag
    assert line.matches("I", "slow")  # message text
    assert not line.matches("I", "missing")


class _FakeProc:
    def __init__(self, lines: list[str]) -> None:
        self.stdout = lines
        self.terminated = False

    def poll(self) -> int | None:
        return None

    def terminate(self) -> None:
        self.terminated = True


def test_reader_streams_lines_and_exits() -> None:
    lines = [THREADTIME + "\n", "10-25 14:30:01.000 1 1 E Boom: crash\n"]
    collected: list[str] = []
    exits: list[object] = []
    reader = LogcatReader(ADB, "SERIAL123", spawn=lambda args: _FakeProc(lines))
    reader.start(lambda line: collected.append(line.message), exits.append)
    reader._thread.join(timeout=2)  # type: ignore[union-attr]
    assert collected == ["Slow operation", "crash"]
    assert exits == [None]  # clean end, no error


def test_reader_passes_serial_and_format() -> None:
    seen: list[list[str]] = []

    def spawn(args):  # type: ignore[no-untyped-def]
        seen.append(list(args))
        return _FakeProc([])

    reader = LogcatReader(ADB, "SERIAL123", spawn=spawn)
    reader.start(lambda _line: None, lambda _err: None)
    reader._thread.join(timeout=2)  # type: ignore[union-attr]
    assert seen[0] == [str(ADB), "-s", "SERIAL123", "logcat", "-v", "threadtime"]
