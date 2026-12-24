"""USB device discovery.

Discovery is split into a pure-Python model (:class:`UsbDevice`, :class:`UsbScanResult`) and
interchangeable backends:

* :class:`WindowsPnpBackend` reads present USB devices from Windows Plug and Play through
  ``Get-CimInstance Win32_PnPEntity``. It needs no extra drivers or libraries and is read-only.
* :class:`MockUsbBackend` returns scripted results for tests and offline development.

Nothing here talks to a phone. It only reads what Windows already knows about attached USB
hardware. Results are labelled as *hints*; ADB/Fastboot (adb_manager, fastboot_manager)
confirm them.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from app.communication.process import CommandRunner, run_command
from app.communication.usb_vendors import (
    ModeHint,
    VendorInfo,
    is_apple_vendor,
    mode_hint_for,
    vendor_for,
)
from app.core.logging_config import SENSITIVE_VALUES, SensitiveValueRegistry, get_logger

log = get_logger("usb")

#: Windows device-manager problem code for "drivers for this device are not installed".
CM_PROB_FAILED_INSTALL = 28

_PNP_ID = re.compile(
    r"^USB\\VID_(?P<vid>[0-9A-F]{4})&PID_(?P<pid>[0-9A-F]{4})(?:&MI_(?P<mi>[0-9A-F]{2}))?"
    r"\\(?P<instance>.+)$",
    re.IGNORECASE,
)


class UsbBackendError(RuntimeError):
    """Raised when a backend cannot enumerate devices (missing tool, timeout, bad output)."""


@dataclass(frozen=True)
class UsbInterface:
    """One function of a composite USB device (for example the ADB interface)."""

    name: str
    problem_code: int = 0


@dataclass(frozen=True)
class UsbDevice:
    """A physical USB device as reported by the operating system.

    ``instance_id`` and ``serial`` are personal data: they are registered for log redaction
    and shown masked in the UI.
    """

    instance_id: str
    vendor_id: str
    product_id: str
    name: str
    manufacturer: str | None = None
    status: str | None = None
    problem_code: int = 0
    interfaces: tuple[UsbInterface, ...] = ()
    serial: str | None = None

    @property
    def key(self) -> str:
        """Stable identity used to diff consecutive scans."""
        return self.instance_id.upper()

    @property
    def vid_pid(self) -> str:
        """``VID:PID`` in the conventional upper-case form."""
        return f"{self.vendor_id}:{self.product_id}"

    @property
    def vendor(self) -> VendorInfo | None:
        """Known Android-related vendor for this VID, if any."""
        return vendor_for(self.vendor_id)

    @property
    def is_android_candidate(self) -> bool:
        """True when the vendor ID belongs to a known Android OEM or chipset maker."""
        return self.vendor is not None

    @property
    def is_apple_device(self) -> bool:
        """True when the vendor ID is Apple's (an iPhone, iPad or iPod touch)."""
        return is_apple_vendor(self.vendor_id)

    @property
    def mode_hint(self) -> ModeHint:
        """Connection mode suggested by Windows device and interface names."""
        return mode_hint_for([self.name, *(i.name for i in self.interfaces)])

    @property
    def worst_problem_code(self) -> int:
        """Highest-priority problem code across the device and its interfaces."""
        codes = [self.problem_code, *(i.problem_code for i in self.interfaces)]
        if CM_PROB_FAILED_INSTALL in codes:
            return CM_PROB_FAILED_INSTALL
        return max(codes)

    @property
    def driver_state(self) -> str:
        """Human-readable driver status: ``OK``, ``Driver missing`` or ``Problem (code N)``."""
        code = self.worst_problem_code
        if code == 0:
            return "OK"
        if code == CM_PROB_FAILED_INSTALL:
            return "Driver missing"
        return f"Problem (code {code})"

    def to_dict(self) -> dict[str, Any]:
        """Structured, already-masked summary suitable for logs and reports."""
        vendor = self.vendor
        return {
            "vid_pid": self.vid_pid,
            "name": self.name,
            "vendor_hint": vendor.name if vendor else None,
            "vendor_kind": vendor.kind.value if vendor else None,
            "mode_hint": self.mode_hint.value,
            "driver_state": self.driver_state,
            "is_apple": self.is_apple_device,
            "interfaces": [i.name for i in self.interfaces],
        }


@dataclass(frozen=True)
class UsbScanResult:
    """Outcome of one discovery pass, in the project's structured-result format."""

    success: bool
    backend: str
    devices: tuple[UsbDevice, ...] = ()
    error: str | None = None
    scanned_at: str = field(
        default_factory=lambda: datetime.now(tz=UTC).isoformat(timespec="seconds")
    )

    @property
    def android_devices(self) -> tuple[UsbDevice, ...]:
        """Only devices whose vendor ID is a known Android vendor."""
        return tuple(d for d in self.devices if d.is_android_candidate)

    @property
    def apple_devices(self) -> tuple[UsbDevice, ...]:
        """Only Apple (iOS) devices."""
        return tuple(d for d in self.devices if d.is_apple_device)

    @property
    def message(self) -> str:
        """One-line summary for status bars."""
        if not self.success:
            return f"USB scan failed: {self.error}"
        return (
            f"{len(self.devices)} USB device(s), {len(self.android_devices)} Android candidate(s)"
        )

    def to_dict(self) -> dict[str, Any]:
        """Structured result as described in the project specification."""
        return {
            "success": self.success,
            "operation": "usb_discovery",
            "backend": self.backend,
            "message": self.message,
            "devices": [d.to_dict() for d in self.devices],
            "error": self.error,
            "scanned_at": self.scanned_at,
        }


class UsbBackend(Protocol):
    """Source of USB devices."""

    name: str

    def list_devices(self) -> list[UsbDevice]:
        """Return attached devices or raise :class:`UsbBackendError`."""
        ...


class WindowsPnpBackend:
    """Read present USB devices from Windows Plug and Play (read-only).

    Args:
        runner: Executes a command and returns the completed process. Injected for tests.
        timeout: Seconds before the PowerShell query is abandoned.
        registry: Where serial numbers are registered for log redaction.
    """

    name = "windows-pnp"

    SCRIPT = (
        "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
        "Get-CimInstance -ClassName Win32_PnPEntity | "
        "Where-Object { $_.PNPDeviceID -like 'USB\\VID_*' } | "
        "Select-Object Name, Manufacturer, PNPDeviceID, Status, ConfigManagerErrorCode | "
        "ConvertTo-Json -Compress -Depth 2"
    )

    def __init__(
        self,
        runner: CommandRunner | None = None,
        timeout: float = 20.0,
        registry: SensitiveValueRegistry | None = None,
    ) -> None:
        self._runner = runner or run_command
        self._timeout = timeout
        self._registry = registry if registry is not None else SENSITIVE_VALUES

    def list_devices(self) -> list[UsbDevice]:
        """Query Windows and return grouped physical devices."""
        args = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", self.SCRIPT]
        try:
            proc = self._runner(args, self._timeout)
        except FileNotFoundError as exc:
            raise UsbBackendError("PowerShell was not found on this system") from exc
        except subprocess.TimeoutExpired as exc:
            raise UsbBackendError(f"USB query timed out after {self._timeout:.0f}s") from exc
        except OSError as exc:
            raise UsbBackendError(f"Could not start PowerShell: {exc}") from exc

        if proc.returncode != 0:
            detail = (proc.stderr or "").strip().splitlines()
            raise UsbBackendError(
                f"PowerShell exited with code {proc.returncode}"
                + (f": {detail[0]}" if detail else "")
            )
        return self.parse(proc.stdout)

    def parse(self, output: str) -> list[UsbDevice]:
        """Parse ``ConvertTo-Json`` output into grouped :class:`UsbDevice` objects.

        Raises:
            UsbBackendError: if the output is not the expected JSON shape.
        """
        text = output.strip()
        if not text:
            return []
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise UsbBackendError(f"Unexpected PowerShell output: {exc}") from exc
        entries = data if isinstance(data, list) else [data]
        if not all(isinstance(e, dict) for e in entries):
            raise UsbBackendError("Unexpected PowerShell output: expected JSON objects")
        return group_pnp_entries(entries, self._registry)


def group_pnp_entries(
    entries: list[dict[str, Any]], registry: SensitiveValueRegistry | None = None
) -> list[UsbDevice]:
    """Combine parent devices and their ``&MI_xx`` interface entries.

    An interface entry is attached to its parent when exactly one parent shares its VID:PID.
    When several identical phones are attached the interfaces cannot be told apart from the
    IDs alone, so they are left unattached (documented limitation for Phase 1).
    """
    registry = registry if registry is not None else SENSITIVE_VALUES
    parents: list[dict[str, Any]] = []
    interfaces: dict[str, list[UsbInterface]] = {}

    for entry in entries:
        pnp_id = str(entry.get("PNPDeviceID") or "")
        match = _PNP_ID.match(pnp_id)
        if not match:
            continue
        vid, pid = match["vid"].upper(), match["pid"].upper()
        problem = int(entry.get("ConfigManagerErrorCode") or 0)
        name = str(entry.get("Name") or "Unknown USB device")
        if match["mi"]:
            interfaces.setdefault(f"{vid}:{pid}", []).append(UsbInterface(name, problem))
            continue
        instance = match["instance"]
        # A USB serial number never contains '&'; Windows-generated instance IDs do.
        serial = instance if "&" not in instance else None
        registry.register(pnp_id, "usb-id")
        registry.register(serial, "serial")
        parents.append(
            {
                "instance_id": pnp_id,
                "vendor_id": vid,
                "product_id": pid,
                "name": name,
                "manufacturer": entry.get("Manufacturer"),
                "status": entry.get("Status"),
                "problem_code": problem,
                "serial": serial,
            }
        )

    counts: dict[str, int] = {}
    for p in parents:
        k = f"{p['vendor_id']}:{p['product_id']}"
        counts[k] = counts.get(k, 0) + 1

    devices = []
    for p in parents:
        k = f"{p['vendor_id']}:{p['product_id']}"
        attached = tuple(interfaces.get(k, [])) if counts[k] == 1 else ()
        devices.append(UsbDevice(interfaces=attached, **p))
    return devices


class MockUsbBackend:
    """Scripted backend for tests: returns queued results in order, then repeats the last.

    Each queued item is either a list of devices or an exception instance to raise
    (to simulate missing drivers, unplugged cables or a failing backend).
    """

    name = "mock"

    def __init__(self, *responses: list[UsbDevice] | Exception) -> None:
        self._responses: list[list[UsbDevice] | Exception] = list(responses) or [[]]
        self.calls = 0

    def queue(self, response: list[UsbDevice] | Exception) -> None:
        """Append another scripted response."""
        self._responses.append(response)

    def list_devices(self) -> list[UsbDevice]:
        """Return (or raise) the next scripted response."""
        index = min(self.calls, len(self._responses) - 1)
        self.calls += 1
        response = self._responses[index]
        if isinstance(response, Exception):
            raise response
        return list(response)


class UnsupportedPlatformBackend:
    """Placeholder for platforms without a discovery backend yet."""

    def __init__(self, platform: str) -> None:
        self.name = f"unsupported-{platform}"
        self._platform = platform

    def list_devices(self) -> list[UsbDevice]:
        """Always fails with an explanation."""
        raise UsbBackendError(
            f"USB discovery is not implemented for '{self._platform}' yet (Windows only in v0.1)"
        )


def default_backend() -> UsbBackend:
    """Pick the discovery backend for the current operating system."""
    if sys.platform == "win32":
        return WindowsPnpBackend()
    return UnsupportedPlatformBackend(sys.platform)


class UsbManager:
    """Application-facing USB discovery service.

    It never raises for backend failures: every call returns a :class:`UsbScanResult`, so the
    UI can show the real reason instead of crashing or showing stale data as current.
    """

    def __init__(self, backend: UsbBackend) -> None:
        self._backend = backend

    @property
    def backend_name(self) -> str:
        """Name of the active backend."""
        return self._backend.name

    def scan(self) -> UsbScanResult:
        """Enumerate devices once."""
        try:
            devices = self._backend.list_devices()
        except UsbBackendError as exc:
            log.warning("USB scan failed", extra={"ctx": {"error": str(exc)}})
            return UsbScanResult(success=False, backend=self.backend_name, error=str(exc))
        except Exception as exc:  # backend bug: report it, never crash the app
            log.exception("USB backend crashed")
            return UsbScanResult(
                success=False, backend=self.backend_name, error=f"Internal error: {exc}"
            )
        result = UsbScanResult(success=True, backend=self.backend_name, devices=tuple(devices))
        log.debug(result.message, extra={"ctx": {"backend": self.backend_name}})
        return result
