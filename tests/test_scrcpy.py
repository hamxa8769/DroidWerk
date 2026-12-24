"""scrcpy locator, argument building and launcher (no real scrcpy)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.communication.platform_tools import PlatformToolError
from app.communication.scrcpy_manager import (
    ScrcpyLauncher,
    ScrcpyOptions,
    build_args,
    locate_scrcpy,
)

SCRCPY = Path("C:/tools/scrcpy.exe")


def test_locate_prefers_configured_then_path(tmp_path: Path) -> None:
    exe = tmp_path / ("scrcpy.exe" if __import__("sys").platform == "win32" else "scrcpy")
    exe.write_text("x")
    assert locate_scrcpy(configured=str(tmp_path), which=lambda _n: None) == exe
    assert locate_scrcpy(which=lambda _n: "C:/path/scrcpy") == Path("C:/path/scrcpy")
    assert locate_scrcpy(which=lambda _n: None) is None


def test_build_args_includes_options() -> None:
    args = build_args(
        SCRCPY, "ABC123", ScrcpyOptions(view_only=True, record_path=Path("out.mp4"), max_size=1024)
    )
    assert args[:3] == [str(SCRCPY), "--serial", "ABC123"]
    assert "--no-control" in args
    assert "--stay-awake" in args
    assert args[args.index("--max-size") + 1] == "1024"
    assert args[args.index("--record") + 1] == "out.mp4"


def test_build_args_rejects_bad_serial() -> None:
    with pytest.raises(PlatformToolError):
        build_args(SCRCPY, "bad; rm -rf /", ScrcpyOptions())


def test_launcher_spawns_and_reports_availability() -> None:
    spawned: list[list[str]] = []
    launcher = ScrcpyLauncher(SCRCPY, spawn=lambda args: spawned.append(list(args)))
    assert launcher.available
    launcher.launch("ABC123", ScrcpyOptions(view_only=True))
    assert spawned and spawned[0][0] == str(SCRCPY) and "--no-control" in spawned[0]


def test_launcher_without_scrcpy_raises() -> None:
    launcher = ScrcpyLauncher(None)
    assert not launcher.available
    with pytest.raises(RuntimeError, match="scrcpy was not found"):
        launcher.launch("ABC123")
