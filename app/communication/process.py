"""Shared, injectable process runner for external tools (PowerShell, adb, fastboot).

Commands are always passed as argument lists (never through a shell), so device-reported
strings can never be interpreted as shell syntax. Tests inject a fake :data:`CommandRunner`.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Sequence

CommandRunner = Callable[[Sequence[str], float], "subprocess.CompletedProcess[str]"]


def run_command(args: Sequence[str], timeout: float) -> subprocess.CompletedProcess[str]:
    """Run ``args`` without a console window and capture UTF-8 output.

    Raises:
        FileNotFoundError: if the executable does not exist.
        subprocess.TimeoutExpired: if the command runs longer than ``timeout`` seconds.
        OSError: for other start-up failures.
    """
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(
        list(args),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=flags,
        check=False,
    )
