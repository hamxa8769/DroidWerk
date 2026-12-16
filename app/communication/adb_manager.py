"""Read-only ADB communication through Google's official ``adb`` binary.

Commands used:

* ``adb devices -l``: list devices and their authorisation state
* ``adb -s <serial> shell getprop``: read system properties
* ``adb -s <serial> shell dumpsys battery``: read the battery level (read-only)
* ``adb -s <serial> reboot [recovery|bootloader|fastboot]``: the only state-changing command,
  run exclusively by the operation manager after the 10-step safety workflow

Nothing here installs, flashes, wipes or changes settings. Only an allow-list of identity
properties (:data:`IDENTITY_PROPS`) is kept, so serial-number and account-related properties
are dropped as soon as they are parsed.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from app.communication.platform_tools import PlatformToolError, validate_serial
from app.communication.process import CommandRunner, run_command
from app.core.logging_config import SENSITIVE_VALUES, SensitiveValueRegistry, get_logger

log = get_logger("adb")


class AdbState(StrEnum):
    """Connection states reported by ``adb devices``."""

    DEVICE = "device"
    UNAUTHORIZED = "unauthorized"
    AUTHORIZING = "authorizing"
    OFFLINE = "offline"
    RECOVERY = "recovery"
    SIDELOAD = "sideload"
    RESCUE = "rescue"
    BOOTLOADER = "bootloader"
    CONNECTING = "connecting"
    NO_PERMISSIONS = "no permissions"
    UNKNOWN = "unknown"

    @property
    def can_read_properties(self) -> bool:
        """True for states where ``getprop`` works (normal boot and recovery with adbd)."""
        return self in (AdbState.DEVICE, AdbState.RECOVERY)

    @property
    def guidance(self) -> str:
        """What the user should do next in this state."""
        return _GUIDANCE.get(self, "")


_GUIDANCE = {
    AdbState.UNAUTHORIZED: "Unlock the phone and accept the 'Allow USB debugging?' prompt.",
    AdbState.AUTHORIZING: "Waiting for the phone to finish authorisation.",
    AdbState.OFFLINE: "Device is offline: reconnect the cable or toggle USB debugging.",
    AdbState.NO_PERMISSIONS: "No permission to access the device: check the USB driver.",
    AdbState.SIDELOAD: "Device is in sideload mode: properties cannot be read.",
    AdbState.RESCUE: "Device is in rescue mode: properties cannot be read.",
    AdbState.CONNECTING: "Device is still connecting.",
}

#: System properties DroidWerk is allowed to keep. Everything else is discarded on parse.
IDENTITY_PROPS: tuple[str, ...] = (
    "ro.product.manufacturer",
    "ro.product.brand",
    "ro.product.model",
    "ro.product.device",
    "ro.product.name",
    "ro.build.version.release",
    "ro.build.version.sdk",
    "ro.build.version.security_patch",
    "ro.build.id",
    "ro.build.display.id",
    "ro.build.type",
    "ro.board.platform",
    "ro.hardware",
    "ro.soc.manufacturer",
    "ro.soc.model",
    "ro.product.cpu.abi",
    "ro.boot.slot_suffix",
    "ro.build.date.utc",
    "ro.build.version.incremental",
    "ro.boot.verifiedbootstate",
    "ro.boot.flash.locked",
    "sys.boot_completed",
    "gsm.version.baseband",
    "gsm.sim.state",
    "gsm.network.type",
)

_STATES = "|".join(
    re.escape(s.value)
    for s in sorted(AdbState, key=lambda s: -len(s.value))
    if s.value != "unknown"
)
_DEVICE_LINE = re.compile(rf"^(?P<serial>\S+)\s+(?P<state>{_STATES})(?:\s*\([^)]*\))?(?P<rest>.*)$")
#: Reboot targets accepted by ``adb reboot`` that DroidWerk may use ("" = normal system boot).
ADB_REBOOT_TARGETS = ("", "recovery", "bootloader", "fastboot")
_BATTERY_LEVEL = re.compile(r"^\s*level:\s*(\d+)\s*$", re.MULTILINE)

_ATTR_KEY = re.compile(r"^[a-z_]+$")
_PROP_LINE = re.compile(r"^\[(?P<key>[^\]]+)\]: \[(?P<value>.*)\]$")


@dataclass(frozen=True)
class AdbDevice:
    """One entry of ``adb devices -l``."""

    serial: str
    state: AdbState
    attributes: dict[str, str] = field(default_factory=dict)

    @property
    def transport(self) -> str:
        """``usb`` or ``network``, judged from the attributes and serial format."""
        if "usb" in self.attributes:
            return "usb"
        return "network" if ":" in self.serial or "._adb" in self.serial else "usb"


def parse_devices(output: str) -> list[AdbDevice]:
    """Parse ``adb devices -l`` output. Daemon start-up chatter and blank lines are ignored."""
    devices: list[AdbDevice] = []
    for raw in output.splitlines():
        line = raw.strip()
        if not line or line.startswith("*") or line.startswith("List of devices"):
            continue
        match = _DEVICE_LINE.match(line)
        if not match:
            log.debug("Unrecognised adb devices line", extra={"ctx": {"line": line[:80]}})
            continue
        attributes: dict[str, str] = {}
        for token in match["rest"].split():
            key, sep, value = token.partition(":")
            if sep and _ATTR_KEY.match(key):
                attributes[key] = value
        devices.append(AdbDevice(match["serial"], AdbState(match["state"]), attributes))
    return devices


def parse_getprop(output: str, allowed: tuple[str, ...] = IDENTITY_PROPS) -> dict[str, str]:
    """Parse ``getprop`` output, keeping only allow-listed, non-empty properties."""
    allowed_set = set(allowed)
    props: dict[str, str] = {}
    for raw in output.splitlines():
        match = _PROP_LINE.match(raw.strip())
        if match and match["key"] in allowed_set and match["value"].strip():
            props[match["key"]] = match["value"].strip()
    return props


class AdbManager:
    """Run read-only adb commands.

    Args:
        adb_path: Validated adb executable (from :class:`PlatformToolsLocator`).
        runner: Process runner (injected in tests).
        registry: Where discovered serials are registered for log redaction.
        timeout: Seconds per command.
    """

    def __init__(
        self,
        adb_path: Path,
        runner: CommandRunner | None = None,
        registry: SensitiveValueRegistry | None = None,
        timeout: float = 10.0,
    ) -> None:
        self._adb = str(adb_path)
        self._runner = runner or run_command
        self._registry = registry if registry is not None else SENSITIVE_VALUES
        self._timeout = timeout

    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        command = [self._adb, *args]
        try:
            proc = self._runner(command, self._timeout)
        except FileNotFoundError as exc:
            raise PlatformToolError("adb executable is missing") from exc
        except subprocess.TimeoutExpired as exc:
            raise PlatformToolError(f"adb did not respond within {self._timeout:.0f} s") from exc
        except OSError as exc:
            raise PlatformToolError(f"could not start adb: {exc}") from exc
        return proc

    def list_devices(self) -> list[AdbDevice]:
        """Return attached devices with their states.

        Raises:
            PlatformToolError: if adb fails or cannot be started.
        """
        proc = self._run("devices", "-l")
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()
            raise PlatformToolError(
                f"adb devices failed (code {proc.returncode})"
                + (f": {detail[0]}" if detail else "")
            )
        devices = parse_devices(proc.stdout)
        for device in devices:
            self._registry.register(device.serial, "serial")
        return devices

    def get_properties(self, serial: str) -> dict[str, str]:
        """Read allow-listed system properties from one device.

        Raises:
            PlatformToolError: if the serial is malformed, adb fails or nothing was returned.
        """
        validate_serial(serial)
        proc = self._run("-s", serial, "shell", "getprop")
        if proc.returncode != 0:
            detail = (proc.stderr or "").strip().splitlines()
            raise PlatformToolError(
                f"getprop failed (code {proc.returncode})" + (f": {detail[0]}" if detail else "")
            )
        props = parse_getprop(proc.stdout)
        if not props:
            raise PlatformToolError("getprop returned no identity properties")
        return props

    def battery_level(self, serial: str) -> int | None:
        """Battery percentage from ``dumpsys battery``, or ``None`` if not reported."""
        validate_serial(serial)
        proc = self._run("-s", serial, "shell", "dumpsys", "battery")
        if proc.returncode != 0:
            return None
        match = _BATTERY_LEVEL.search(proc.stdout)
        return int(match.group(1)) if match else None

    def reboot(self, serial: str, target: str = "") -> None:
        """Reboot into ``target`` (one of :data:`ADB_REBOOT_TARGETS`).

        Only the operation manager calls this, after confirmation.

        Raises:
            PlatformToolError: for an unknown target, a malformed serial or a failed command.
        """
        if target not in ADB_REBOOT_TARGETS:
            raise PlatformToolError(f"Unsupported reboot target: {target!r}")
        validate_serial(serial)
        args = ["-s", serial, "reboot"] + ([target] if target else [])
        proc = self._run(*args)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()
            raise PlatformToolError(
                f"adb reboot failed (code {proc.returncode})" + (f": {detail[0]}" if detail else "")
            )
        log.info("adb reboot sent", extra={"ctx": {"target": target or "system"}})
