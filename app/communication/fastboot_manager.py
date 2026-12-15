"""Read-only Fastboot communication through Google's official ``fastboot`` binary.

Commands used:

* ``fastboot devices``: list devices in bootloader or fastbootd mode
* ``fastboot -s <serial> getvar all``: read bootloader variables
* ``fastboot -s <serial> reboot [bootloader|recovery|fastboot]``: the only state-changing
  command, run exclusively by the operation manager after the 10-step safety workflow

No flash, erase, oem, flashing-unlock or boot-image command exists in this module (enforced by
a test). Only allow-listed variables (:data:`IDENTITY_VARS`) are kept.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.communication.platform_tools import PlatformToolError, validate_serial
from app.communication.process import CommandRunner, run_command
from app.core.logging_config import SENSITIVE_VALUES, SensitiveValueRegistry, get_logger

log = get_logger("fastboot")

#: Bootloader variables DroidWerk is allowed to keep.
IDENTITY_VARS: tuple[str, ...] = (
    "product",
    "variant",
    "hw-revision",
    "version-bootloader",
    "version-baseband",
    "secure",
    "unlocked",
    "current-slot",
    "slot-count",
    "is-userspace",
)

#: Reboot targets DroidWerk may use ("" = normal system boot).
FASTBOOT_REBOOT_TARGETS = ("", "bootloader", "recovery", "fastboot")

_DEVICE_LINE = re.compile(r"^(?P<serial>\S+)\s+(?P<mode>fastboot|fastbootd)\b")
_VAR_LINE = re.compile(r"^\(bootloader\)\s+(?P<key>.+?):\s?(?P<value>.*)$")


@dataclass(frozen=True)
class FastbootDevice:
    """One entry of ``fastboot devices``."""

    serial: str
    mode: str  # "fastboot" (bootloader) or "fastbootd" (userspace)


def parse_devices(output: str) -> list[FastbootDevice]:
    """Parse ``fastboot devices`` output."""
    devices = []
    for raw in output.splitlines():
        match = _DEVICE_LINE.match(raw.strip())
        if match:
            devices.append(FastbootDevice(match["serial"], match["mode"]))
    return devices


def parse_getvar(output: str, allowed: tuple[str, ...] = IDENTITY_VARS) -> dict[str, str]:
    """Parse ``getvar all`` output (fastboot prints it on stderr), keeping allow-listed keys."""
    allowed_set = set(allowed)
    values: dict[str, str] = {}
    for raw in output.splitlines():
        match = _VAR_LINE.match(raw.strip())
        if match and match["key"] in allowed_set and match["value"].strip():
            values.setdefault(match["key"], match["value"].strip())
    return values


class FastbootManager:
    """Run read-only fastboot commands.

    Args:
        fastboot_path: Validated fastboot executable.
        runner: Process runner (injected in tests).
        registry: Where discovered serials are registered for log redaction.
        timeout: Seconds per command (``getvar all`` can take several seconds).
    """

    def __init__(
        self,
        fastboot_path: Path,
        runner: CommandRunner | None = None,
        registry: SensitiveValueRegistry | None = None,
        timeout: float = 15.0,
    ) -> None:
        self._fastboot = str(fastboot_path)
        self._runner = runner or run_command
        self._registry = registry if registry is not None else SENSITIVE_VALUES
        self._timeout = timeout

    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        try:
            return self._runner([self._fastboot, *args], self._timeout)
        except FileNotFoundError as exc:
            raise PlatformToolError("fastboot executable is missing") from exc
        except subprocess.TimeoutExpired as exc:
            raise PlatformToolError(
                f"fastboot did not respond within {self._timeout:.0f} s"
            ) from exc
        except OSError as exc:
            raise PlatformToolError(f"could not start fastboot: {exc}") from exc

    def list_devices(self) -> list[FastbootDevice]:
        """Return devices currently in bootloader or fastbootd mode."""
        proc = self._run("devices")
        if proc.returncode != 0:
            raise PlatformToolError(f"fastboot devices failed (code {proc.returncode})")
        devices = parse_devices(proc.stdout)
        for device in devices:
            self._registry.register(device.serial, "serial")
        return devices

    def get_variables(self, serial: str) -> dict[str, str]:
        """Read allow-listed bootloader variables from one device.

        Some bootloaders end ``getvar all`` with a non-zero exit code after printing every
        variable, so output is accepted whenever it contains recognised variables.
        """
        validate_serial(serial)
        proc = self._run("-s", serial, "getvar", "all")
        values = parse_getvar(f"{proc.stderr}\n{proc.stdout}")
        if not values:
            raise PlatformToolError(
                f"getvar returned no identity variables (code {proc.returncode})"
            )
        return values

    def reboot(self, serial: str, target: str = "") -> None:
        """Reboot into ``target`` (one of :data:`FASTBOOT_REBOOT_TARGETS`).

        Only the operation manager calls this, after confirmation.
        """
        if target not in FASTBOOT_REBOOT_TARGETS:
            raise PlatformToolError(f"Unsupported reboot target: {target!r}")
        validate_serial(serial)
        args = ["-s", serial, "reboot"] + ([target] if target else [])
        proc = self._run(*args)
        if proc.returncode != 0:
            raise PlatformToolError(f"fastboot reboot failed (code {proc.returncode})")
        log.info("fastboot reboot sent", extra={"ctx": {"target": target or "system"}})
