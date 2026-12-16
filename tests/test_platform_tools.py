"""Locating and validating adb/fastboot."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.communication.platform_tools import (
    EXE_SUFFIX,
    PlatformToolError,
    PlatformTools,
    PlatformToolsLocator,
    ToolInfo,
    validate_serial,
)

ADB_VERSION = (
    0,
    "Android Debug Bridge version 1.0.41\nVersion 35.0.2-12147458\nInstalled as C:\\pt\\adb.exe\n",
    "",
)
FASTBOOT_VERSION = (0, "fastboot version 35.0.2-12147458\nInstalled as C:\\pt\\fastboot.exe\n", "")


def _make_tools(folder: Path, names: tuple[str, ...] = ("adb", "fastboot")) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / f"{name}{EXE_SUFFIX}").write_bytes(b"")
    return folder


def _locator(root: Path, runner, env=None, which=None) -> PlatformToolsLocator:  # type: ignore[no-untyped-def]
    return PlatformToolsLocator(root, runner=runner, env=env or {}, which=which or (lambda n: None))


def test_configured_folder_wins(tmp_path: Path, fake_runner) -> None:  # type: ignore[no-untyped-def]
    configured = _make_tools(tmp_path / "custom")
    _make_tools(tmp_path / "sdk" / "platform-tools")
    runner = fake_runner(
        {("adb", "version"): ADB_VERSION, ("fastboot", "--version"): FASTBOOT_VERSION}
    )
    tools = _locator(tmp_path, runner, env={"ANDROID_HOME": str(tmp_path / "sdk")}).locate(
        str(configured)
    )
    assert tools.adb is not None and tools.adb.path.parent == configured
    assert tools.adb.version == "35.0.2-12147458"
    assert tools.adb.label() == "adb 35.0.2"
    assert tools.fastboot is not None and tools.fastboot.version == "35.0.2-12147458"


def test_candidate_order(tmp_path: Path) -> None:
    env = {
        "ANDROID_HOME": "C:/sdk",
        "ANDROID_SDK_ROOT": "C:/sdk",  # duplicate is removed
        "LOCALAPPDATA": "C:/Users/x/AppData/Local",
    }
    dirs = PlatformToolsLocator(tmp_path, env=env, which=lambda n: None).candidate_dirs("D:/pt")
    assert dirs == [
        Path("D:/pt"),
        tmp_path / "data" / "platform-tools",
        Path("C:/sdk/platform-tools"),
        Path("C:/Users/x/AppData/Local/Android/Sdk/platform-tools"),
    ]


def test_path_lookup_is_used_last(tmp_path: Path, fake_runner) -> None:  # type: ignore[no-untyped-def]
    on_path = _make_tools(tmp_path / "onpath", ("adb",)) / f"adb{EXE_SUFFIX}"
    runner = fake_runner({("adb", "version"): ADB_VERSION})
    tools = _locator(
        tmp_path, runner, which=lambda n: str(on_path) if n == "adb" else None
    ).locate()
    assert tools.adb is not None and tools.adb.path == on_path
    assert tools.fastboot is None
    assert "missing: fastboot" in tools.summary()


def test_nothing_found(no_tools_locator) -> None:  # type: ignore[no-untyped-def]
    tools = no_tools_locator.locate()
    assert not tools.available
    assert "not found" in tools.summary()


@pytest.mark.parametrize(
    ("response", "problem"),
    [
        ((0, "hello world", ""), "does not look like"),
        ((1, "", "boom"), "exited with code 1"),
        (subprocess.TimeoutExpired("adb", 10), "did not respond"),
        (PermissionError("denied"), "could not start"),
        (FileNotFoundError(), "file not found"),
    ],
)
def test_invalid_binaries_are_skipped_with_reason(
    tmp_path: Path,
    fake_runner,
    response,
    problem: str,  # type: ignore[no-untyped-def]
) -> None:
    folder = _make_tools(tmp_path / "pt", ("adb",))
    tools = _locator(tmp_path, fake_runner({("adb", "version"): response})).locate(str(folder))
    assert tools.adb is None
    assert any(problem in p for p in tools.problems)


def test_falls_back_to_next_candidate_when_first_is_broken(
    tmp_path: Path,
    fake_runner,  # type: ignore[no-untyped-def]
) -> None:
    broken = _make_tools(tmp_path / "broken", ("adb",))
    good = _make_tools(tmp_path / "data" / "platform-tools", ("adb",))
    calls = {"n": 0}

    def runner(args, timeout):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if Path(args[0]).parent == broken:
            return subprocess.CompletedProcess(args, 1, "", "corrupt")
        return subprocess.CompletedProcess(args, 0, ADB_VERSION[1], "")

    tools = _locator(tmp_path, runner).locate(str(broken))
    assert tools.adb is not None and tools.adb.path.parent == good
    assert calls["n"] == 2


@pytest.mark.parametrize(
    "serial", ["R58M123ABCD", "emulator-5554", "192.168.1.20:5555", "adb-XYZ._adb-tls-connect._tcp"]
)
def test_valid_serials(serial: str) -> None:
    assert validate_serial(serial) == serial


@pytest.mark.parametrize("serial", ["", "abc def", "x;rm -rf", "$(whoami)", "a" * 200, "a\nb"])
def test_suspicious_serials_are_refused(serial: str) -> None:
    with pytest.raises(PlatformToolError):
        validate_serial(serial)


def test_summary_with_both_tools() -> None:
    tools = PlatformTools(
        adb=ToolInfo("adb", Path("a"), "35.0.2-1"),
        fastboot=ToolInfo("fastboot", Path("f"), "35.0.2-1"),
    )
    assert tools.summary() == "adb 35.0.2 · fastboot 35.0.2"
