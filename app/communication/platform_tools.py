"""Locate and validate Google's official Android SDK Platform-Tools (``adb`` and ``fastboot``).

DroidWerk never bundles or downloads these binaries itself. Install them from
https://developer.android.com/tools/releases/platform-tools and either add the folder to
``PATH`` or choose it in *Settings → Platform-tools folder*.

Search order (first usable binary wins):

1. The folder configured in Settings
2. ``data/platform-tools`` inside the DroidWerk folder
3. ``%ANDROID_HOME%\\platform-tools`` and ``%ANDROID_SDK_ROOT%\\platform-tools``
4. ``%LOCALAPPDATA%\\Android\\Sdk\\platform-tools`` (Android Studio default)
5. ``PATH``
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from app.communication.process import CommandRunner, run_command
from app.core.logging_config import get_logger

log = get_logger("platform-tools")

PLATFORM_TOOLS_URL = "https://developer.android.com/tools/releases/platform-tools"
EXE_SUFFIX = ".exe" if sys.platform == "win32" else ""

_ADB_VERSION = re.compile(r"^Version\s+(\S+)", re.MULTILINE)
_ADB_PROTOCOL = re.compile(r"Android Debug Bridge version\s+(\S+)")
_FASTBOOT_VERSION = re.compile(r"fastboot version\s+(\S+)")

#: Characters adb/fastboot use in USB and network serials. Anything else is refused before it
#: reaches a command line.
SERIAL_PATTERN = re.compile(r"^[A-Za-z0-9._:\-]{1,128}$")


class PlatformToolError(RuntimeError):
    """Raised when adb or fastboot cannot be run or returns unusable output."""


def validate_serial(serial: str) -> str:
    """Return ``serial`` if it only contains characters adb/fastboot use, else raise."""
    if not SERIAL_PATTERN.match(serial):
        raise PlatformToolError("Refusing to use a device serial with unexpected characters")
    return serial


@dataclass(frozen=True)
class ToolInfo:
    """A validated executable."""

    name: str
    path: Path
    version: str

    def label(self) -> str:
        """Short form for status chips, e.g. ``adb 35.0.2``."""
        return f"{self.name} {self.version.split('-')[0]}"


@dataclass(frozen=True)
class PlatformTools:
    """Result of a locate pass. Either tool may be missing."""

    adb: ToolInfo | None = None
    fastboot: ToolInfo | None = None
    searched: tuple[str, ...] = ()
    problems: tuple[str, ...] = field(default_factory=tuple)

    @property
    def available(self) -> bool:
        """True when at least adb was found."""
        return self.adb is not None

    def summary(self) -> str:
        """One line for the Settings page."""
        if self.adb is None and self.fastboot is None:
            return "adb and fastboot not found. Install Android SDK Platform-Tools."
        parts = [t.label() for t in (self.adb, self.fastboot) if t is not None]
        missing = [n for n, t in (("adb", self.adb), ("fastboot", self.fastboot)) if t is None]
        text = " · ".join(parts)
        return text + (f" · missing: {', '.join(missing)}" if missing else "")


class PlatformToolsLocator:
    """Find adb/fastboot and confirm they run.

    Args:
        app_root: DroidWerk folder (``data/platform-tools`` is checked inside it).
        runner: Process runner (injected in tests).
        env: Environment variables to read (defaults to ``os.environ``).
        which: ``shutil.which`` replacement (injected in tests).
    """

    def __init__(
        self,
        app_root: Path,
        runner: CommandRunner | None = None,
        env: Mapping[str, str] | None = None,
        which: object = None,
    ) -> None:
        self._root = app_root
        self._runner = runner or run_command
        self._env = env if env is not None else os.environ
        self._which = which if which is not None else shutil.which

    def candidate_dirs(self, configured: str = "") -> list[Path]:
        """Folders to search, in priority order, without duplicates."""
        dirs: list[Path] = []
        if configured.strip():
            dirs.append(Path(configured.strip()))
        dirs.append(self._root / "data" / "platform-tools")
        for var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
            value = self._env.get(var)
            if value:
                dirs.append(Path(value) / "platform-tools")
        local = self._env.get("LOCALAPPDATA")
        if local:
            dirs.append(Path(local) / "Android" / "Sdk" / "platform-tools")
        unique: list[Path] = []
        for d in dirs:
            if d not in unique:
                unique.append(d)
        return unique

    def locate(self, configured: str = "") -> PlatformTools:
        """Search every candidate and return what was found and validated."""
        searched: list[str] = []
        problems: list[str] = []
        found: dict[str, ToolInfo] = {}
        for name in ("adb", "fastboot"):
            for candidate in self._candidates(name, configured):
                searched.append(str(candidate))
                try:
                    found[name] = self._validate(name, candidate)
                    break
                except PlatformToolError as exc:
                    problems.append(f"{candidate}: {exc}")
        result = PlatformTools(
            adb=found.get("adb"),
            fastboot=found.get("fastboot"),
            searched=tuple(dict.fromkeys(searched)),
            problems=tuple(problems),
        )
        log.info(
            "Platform-tools located",
            extra={"ctx": {"summary": result.summary(), "problems": len(problems)}},
        )
        return result

    def _candidates(self, name: str, configured: str) -> list[Path]:
        exe = name + EXE_SUFFIX
        paths = [d / exe for d in self.candidate_dirs(configured) if (d / exe).is_file()]
        on_path = self._which(name)  # type: ignore[operator]
        if on_path:
            p = Path(str(on_path))
            if p not in paths:
                paths.append(p)
        return paths

    def _validate(self, name: str, path: Path) -> ToolInfo:
        args = [str(path), "version"] if name == "adb" else [str(path), "--version"]
        try:
            proc = self._runner(args, 10.0)
        except FileNotFoundError as exc:
            raise PlatformToolError("file not found") from exc
        except subprocess.TimeoutExpired as exc:
            raise PlatformToolError("did not respond within 10 s") from exc
        except OSError as exc:
            raise PlatformToolError(f"could not start: {exc}") from exc
        output = f"{proc.stdout}\n{proc.stderr}"
        if proc.returncode != 0:
            raise PlatformToolError(f"exited with code {proc.returncode}")
        if name == "adb":
            match = _ADB_VERSION.search(output) or _ADB_PROTOCOL.search(output)
        else:
            match = _FASTBOOT_VERSION.search(output)
        if not match:
            raise PlatformToolError("output does not look like Google platform-tools")
        return ToolInfo(name=name, path=path, version=match.group(1))
