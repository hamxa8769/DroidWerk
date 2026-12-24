"""Read-only identification of Apple iOS devices (iPhone, iPad, iPod touch).

iOS devices do not speak ADB/Fastboot. They speak the usbmux / lockdown protocol, which the
open-source **libimobiledevice** tools expose on the command line. DroidWerk uses only their
read-only subcommands, located and run the same careful way as ``adb``/``fastboot``:

* ``idevice_id -l`` — list the UDIDs of attached devices
* ``ideviceinfo -u <udid>`` — read lockdown values (device name, model, iOS version, build)
* ``ideviceinfo -u <udid> -q com.apple.mobile.battery`` — read the battery level (read-only)

Nothing here restores, activates, pairs-to-wipe, or changes anything on the device.

**Never implemented (the iOS equivalent of the Android bans):** iCloud Activation Lock bypass,
passcode / screen-time removal, "iCloud unlock", or any jailbreak/exploit. The legitimate route
for a locked-out owner is Apple's account recovery and proof-of-purchase process. See
``docs/SAFETY.md``.

Like Android serials, the UDID and hardware serial are personal data: they are registered for
log redaction and shown masked.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from app.communication.process import CommandRunner, run_command
from app.core.logging_config import (
    SENSITIVE_VALUES,
    SensitiveValueRegistry,
    get_logger,
    mask_identifier,
)

log = get_logger("ios")

LIBIMOBILEDEVICE_URL = "https://libimobiledevice.org/"

#: UDIDs are 25 or 40 hex/alphanumeric chars (modern and legacy forms).
_UDID_PATTERN = re.compile(r"^[0-9A-Fa-f]{40}$|^[0-9A-F]{8}-[0-9A-F]{16}$")
_INFO_LINE = re.compile(r"^(?P<key>[A-Za-z0-9._]+):\s(?P<value>.*)$")

#: Lockdown keys worth reading. Identity only; no account, phone-number or push tokens.
IDENTITY_KEYS: tuple[str, ...] = (
    "DeviceName",
    "ProductType",
    "ProductName",
    "ProductVersion",
    "BuildVersion",
    "ModelNumber",
    "HardwareModel",
    "CPUArchitecture",
    "DeviceClass",
    "ChipID",
)

#: A small ``ProductType`` → marketing-name table. Not exhaustive: unknown types fall back to
#: the raw identifier, which is still accurate.
_MARKETING_NAMES: dict[str, str] = {
    "iPhone14,2": "iPhone 13 Pro",
    "iPhone14,3": "iPhone 13 Pro Max",
    "iPhone14,4": "iPhone 13 mini",
    "iPhone14,5": "iPhone 13",
    "iPhone14,7": "iPhone 14",
    "iPhone14,8": "iPhone 14 Plus",
    "iPhone15,2": "iPhone 14 Pro",
    "iPhone15,3": "iPhone 14 Pro Max",
    "iPhone15,4": "iPhone 15",
    "iPhone15,5": "iPhone 15 Plus",
    "iPhone16,1": "iPhone 15 Pro",
    "iPhone16,2": "iPhone 15 Pro Max",
    "iPad13,1": "iPad Air (4th gen)",
    "iPad14,1": "iPad mini (6th gen)",
}


def marketing_name(product_type: str | None) -> str | None:
    """Marketing name for a ``ProductType`` identifier, or the identifier itself."""
    if not product_type:
        return None
    return _MARKETING_NAMES.get(product_type, product_type)


def validate_udid(udid: str) -> str:
    """Return ``udid`` if it has the expected shape, else raise (defends the command line)."""
    if not _UDID_PATTERN.match(udid):
        raise IosToolError("Refusing to use a device UDID with unexpected characters")
    return udid


class IosToolError(RuntimeError):
    """Raised when the libimobiledevice tools are missing or return unusable output."""


@dataclass(frozen=True)
class AppleIdentity:
    """Read-only facts about one iOS device (fields come straight from lockdown)."""

    udid: str
    name: str | None = None
    product_type: str | None = None
    product_version: str | None = None
    build_version: str | None = None
    model_number: str | None = None
    hardware_model: str | None = None
    cpu_architecture: str | None = None
    device_class: str | None = None
    battery_level: int | None = None
    battery_charging: bool | None = None
    total_bytes: int | None = None
    free_bytes: int | None = None
    error: str | None = None

    @property
    def storage_summary(self) -> str | None:
        """``52 / 128 GB free`` style string, when known."""
        if self.total_bytes is None:
            return None
        gb = 1000**3
        if self.free_bytes is not None:
            return f"{self.free_bytes / gb:.0f} / {self.total_bytes / gb:.0f} GB free"
        return f"{self.total_bytes / gb:.0f} GB"

    @property
    def masked_udid(self) -> str:
        """Hashed token safe to show and log."""
        return mask_identifier(self.udid, "udid")

    @property
    def display_name(self) -> str:
        """Best human label: the user-set name, the marketing model, or the device class."""
        if self.name:
            return self.name
        model = marketing_name(self.product_type)
        if model:
            return model
        return self.device_class or "iOS device"

    @property
    def os_summary(self) -> str | None:
        """``iOS 17.4 (21E219)`` style string, when known."""
        if not self.product_version:
            return None
        build = f" ({self.build_version})" if self.build_version else ""
        return f"iOS {self.product_version}{build}"


def parse_ideviceinfo(output: str, allowed: tuple[str, ...] = IDENTITY_KEYS) -> dict[str, str]:
    """Parse ``ideviceinfo`` ``Key: value`` lines, keeping only allow-listed, non-empty keys."""
    allowed_set = set(allowed)
    values: dict[str, str] = {}
    for raw in output.splitlines():
        match = _INFO_LINE.match(raw.rstrip())
        if match and match["key"] in allowed_set and match["value"].strip():
            values[match["key"]] = match["value"].strip()
    return values


def parse_battery(output: str) -> tuple[int | None, bool | None]:
    """Parse the battery query output into ``(level, charging)``."""
    level: int | None = None
    charging: bool | None = None
    for raw in output.splitlines():
        match = _INFO_LINE.match(raw.rstrip())
        if not match:
            continue
        key, value = match["key"], match["value"].strip()
        if key == "BatteryCurrentCapacity" and value.isdigit():
            level = int(value)
        elif key == "BatteryIsCharging":
            charging = value.lower() == "true"
    return level, charging


def parse_disk_usage(output: str) -> tuple[int | None, int | None]:
    """Parse the ``com.apple.disk_usage`` query into ``(total_bytes, free_bytes)``."""
    values: dict[str, int] = {}
    for raw in output.splitlines():
        match = _INFO_LINE.match(raw.rstrip())
        if match and match["value"].strip().isdigit():
            values[match["key"]] = int(match["value"].strip())
    total = values.get("TotalDiskCapacity")
    free = values.get("TotalDataAvailable") or values.get("AmountDataAvailable")
    return total, free


def identity_from_info(
    udid: str, info: Mapping[str, str], battery: tuple[int | None, bool | None] = (None, None)
) -> AppleIdentity:
    """Build an :class:`AppleIdentity` from parsed lockdown values."""
    return AppleIdentity(
        udid=udid,
        name=info.get("DeviceName"),
        product_type=info.get("ProductType"),
        product_version=info.get("ProductVersion"),
        build_version=info.get("BuildVersion"),
        model_number=info.get("ModelNumber"),
        hardware_model=info.get("HardwareModel"),
        cpu_architecture=info.get("CPUArchitecture"),
        device_class=info.get("DeviceClass"),
        battery_level=battery[0],
        battery_charging=battery[1],
    )


def locate_idevice_tools(
    configured: str = "",
    which: object = None,
    env_path_dirs: tuple[Path, ...] = (),
) -> dict[str, Path]:
    """Find the libimobiledevice executables. Returns a map of tool name to path (if found)."""
    which_fn = which if which is not None else shutil.which
    suffix = ".exe" if sys.platform == "win32" else ""
    found: dict[str, Path] = {}
    for name in ("idevice_id", "ideviceinfo", "idevicebackup2"):
        exe = name + suffix
        for folder in ((Path(configured),) if configured.strip() else ()) + env_path_dirs:
            candidate = folder / exe
            if candidate.is_file():
                found[name] = candidate
                break
        else:
            on_path = which_fn(name)  # type: ignore[operator]
            if on_path:
                found[name] = Path(str(on_path))
    return found


class AppleService:
    """List and read iOS devices through libimobiledevice (read-only).

    Args:
        tools: Map of tool name to executable path (from :func:`locate_idevice_tools`).
        runner: Process runner (injected in tests).
        registry: Where discovered UDIDs/serials are registered for log redaction.
        timeout: Seconds per command.
    """

    def __init__(
        self,
        tools: Mapping[str, Path],
        runner: CommandRunner | None = None,
        registry: SensitiveValueRegistry | None = None,
        timeout: float = 10.0,
    ) -> None:
        self._tools = dict(tools)
        self._runner = runner or run_command
        self._registry = registry if registry is not None else SENSITIVE_VALUES
        self._timeout = timeout

    @property
    def available(self) -> bool:
        """True when at least ``idevice_id`` and ``ideviceinfo`` were found."""
        return "idevice_id" in self._tools and "ideviceinfo" in self._tools

    @property
    def backup_available(self) -> bool:
        """True when ``idevicebackup2`` (for backups) was found."""
        return "idevicebackup2" in self._tools

    def _run(
        self, tool: str, *args: str, timeout: float | None = None
    ) -> subprocess.CompletedProcess[str]:
        path = self._tools.get(tool)
        if path is None:
            raise IosToolError(f"{tool} is not installed")
        try:
            return self._runner([str(path), *args], timeout or self._timeout)
        except FileNotFoundError as exc:
            raise IosToolError(f"{tool} could not be started") from exc
        except subprocess.TimeoutExpired as exc:
            raise IosToolError(f"{tool} did not respond in time") from exc

    def backup_command(self, udid: str, dest: Path) -> list[str]:
        """The read-only ``idevicebackup2 backup`` command line (serial validated)."""
        validate_udid(udid)
        tool = self._tools.get("idevicebackup2")
        if tool is None:
            raise IosToolError("idevicebackup2 is not installed")
        return [str(tool), "-u", udid, "backup", "--full", str(dest)]

    def run_backup(self, udid: str, dest: Path, timeout: float = 3600.0) -> tuple[bool, str]:
        """Run an official iTunes-style backup to ``dest`` (reads data off the device only).

        This never writes to or modifies the device. Returns ``(ok, message)``.
        """
        dest.mkdir(parents=True, exist_ok=True)
        args = self.backup_command(udid, dest)
        try:
            proc = self._runner(args, timeout)
        except FileNotFoundError as exc:
            return False, f"idevicebackup2 could not be started: {exc}"
        except subprocess.TimeoutExpired:
            return False, "Backup timed out."
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()
            return False, "Backup failed" + (f": {detail[-1]}" if detail else ".")
        log.info("iOS backup completed", extra={"ctx": {"dest": str(dest)}})
        return True, f"Backup completed to {dest}."

    def list_udids(self) -> list[str]:
        """UDIDs of attached devices from ``idevice_id -l``."""
        proc = self._run("idevice_id", "-l")
        if proc.returncode != 0:
            raise IosToolError("idevice_id failed")
        udids = []
        for line in proc.stdout.splitlines():
            token = line.strip()
            if token and _UDID_PATTERN.match(token):
                self._registry.register(token, "udid")
                udids.append(token)
        return udids

    def read_identity(self, udid: str) -> AppleIdentity:
        """Read lockdown identity and battery for one device (read-only)."""
        validate_udid(udid)
        self._registry.register(udid, "udid")
        info_proc = self._run("ideviceinfo", "-u", udid)
        if info_proc.returncode != 0:
            detail = (info_proc.stderr or "").strip().splitlines()
            hint = detail[0] if detail else "the device may be locked or not trusted"
            return AppleIdentity(udid=udid, error=f"Could not read device info: {hint}")
        info = parse_ideviceinfo(info_proc.stdout)
        serial = info.pop("SerialNumber", None)
        if serial:
            self._registry.register(serial)
        battery: tuple[int | None, bool | None] = (None, None)
        try:
            bat_proc = self._run("ideviceinfo", "-u", udid, "-q", "com.apple.mobile.battery")
            if bat_proc.returncode == 0:
                battery = parse_battery(bat_proc.stdout)
        except IosToolError:
            pass  # battery is a best-effort read; never fail identification on it
        identity = identity_from_info(udid, info, battery)
        try:
            disk_proc = self._run("ideviceinfo", "-u", udid, "-q", "com.apple.disk_usage")
            if disk_proc.returncode == 0:
                total, free = parse_disk_usage(disk_proc.stdout)
                identity = replace(identity, total_bytes=total, free_bytes=free)
        except IosToolError:
            pass  # storage is a best-effort read too
        return identity

    def poll(self) -> list[AppleIdentity]:
        """List attached iOS devices and read each one. Never raises for a single bad device."""
        if not self.available:
            return []
        try:
            udids = self.list_udids()
        except IosToolError as exc:
            log.warning("iOS listing failed", extra={"ctx": {"error": str(exc)}})
            return []
        identities = []
        for udid in udids:
            try:
                identities.append(self.read_identity(udid))
            except IosToolError as exc:
                identities.append(AppleIdentity(udid=udid, error=str(exc)))
        for identity in identities:
            log.info(
                "iOS device identified",
                extra={
                    "ctx": {
                        "model": identity.product_type,
                        "ios": identity.product_version,
                        "ok": identity.error is None,
                    }
                },
            )
        return identities
