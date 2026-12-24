"""Launch scrcpy to mirror and control a connected Android device.

`scrcpy <https://github.com/Genymobile/scrcpy>`_ is a free, open-source (Apache-2.0) tool that
mirrors an Android device over ADB. DroidWerk does not embed or reimplement it: it locates the
``scrcpy`` executable and launches it in its own window for the active device, optionally
view-only or recording to a file.

scrcpy itself only mirrors and controls the screen over the ADB channel the user has already
authorised; it installs, flashes and changes nothing on the device.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from app.communication.platform_tools import validate_serial
from app.core.logging_config import get_logger

log = get_logger("scrcpy")

SCRCPY_URL = "https://github.com/Genymobile/scrcpy"
_EXE = "scrcpy.exe" if sys.platform == "win32" else "scrcpy"

#: Spawns a detached process. Injected in tests.
Spawn = Callable[[Sequence[str]], object]


def locate_scrcpy(
    configured: str = "",
    which: object = None,
    extra_dirs: tuple[Path, ...] = (),
) -> Path | None:
    """Find the scrcpy executable in a configured folder, extra folders, or on ``PATH``."""
    which_fn = which if which is not None else shutil.which
    for folder in ((Path(configured),) if configured.strip() else ()) + extra_dirs:
        candidate = folder / _EXE
        if candidate.is_file():
            return candidate
    found = which_fn("scrcpy")  # type: ignore[operator]
    return Path(str(found)) if found else None


@dataclass(frozen=True)
class ScrcpyOptions:
    """How to open the mirror."""

    view_only: bool = False
    turn_screen_off: bool = False
    stay_awake: bool = True
    max_size: int | None = None
    record_path: Path | None = None


def build_args(scrcpy: Path, serial: str, options: ScrcpyOptions) -> list[str]:
    """Build the scrcpy command line for one device (serial validated)."""
    validate_serial(serial)
    args = [str(scrcpy), "--serial", serial, "--window-title", "DroidWerk mirror"]
    if options.view_only:
        args.append("--no-control")
    if options.turn_screen_off:
        args.append("--turn-screen-off")
    if options.stay_awake:
        args.append("--stay-awake")
    if options.max_size and options.max_size > 0:
        args += ["--max-size", str(options.max_size)]
    if options.record_path is not None:
        args += ["--record", str(options.record_path)]
    return args


def _spawn_detached(args: Sequence[str]) -> object:
    """Launch a process in its own window, detached from DroidWerk."""
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0
    )
    return subprocess.Popen(list(args), creationflags=flags, close_fds=True)


class ScrcpyLauncher:
    """Locate and launch scrcpy for a device.

    Args:
        scrcpy_path: The scrcpy executable, or ``None`` when it was not found.
        spawn: Process spawner (injected in tests).
    """

    def __init__(self, scrcpy_path: Path | None, spawn: Spawn | None = None) -> None:
        self._path = scrcpy_path
        self._spawn = spawn or _spawn_detached

    @property
    def available(self) -> bool:
        """True when scrcpy was found."""
        return self._path is not None

    @property
    def path(self) -> Path | None:
        """The located scrcpy executable, if any."""
        return self._path

    def launch(self, serial: str, options: ScrcpyOptions | None = None) -> object:
        """Open the mirror for ``serial``. Returns the spawned process handle.

        Raises:
            RuntimeError: if scrcpy was not found.
        """
        if self._path is None:
            raise RuntimeError("scrcpy was not found. Install it and add it to PATH.")
        options = options or ScrcpyOptions()
        args = build_args(self._path, serial, options)
        log.info("Launching scrcpy", extra={"ctx": {"view_only": options.view_only}})
        return self._spawn(args)
