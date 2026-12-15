"""Detect devices arriving and leaving between consecutive USB scans.

The monitor is pure Python and has no timer of its own. The UI drives it from a background
thread, and tests drive it directly with a mock backend.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.communication.usb_manager import UsbDevice, UsbManager, UsbScanResult
from app.core.logging_config import get_logger

log = get_logger("connection")


@dataclass(frozen=True)
class ConnectionChange:
    """Difference between two successful scans."""

    arrived: tuple[UsbDevice, ...] = ()
    removed: tuple[UsbDevice, ...] = ()

    @property
    def has_changes(self) -> bool:
        """True when any device arrived or left."""
        return bool(self.arrived or self.removed)


class ConnectionMonitor:
    """Keep the last known device set and report changes on each poll.

    A failed scan does **not** count as "all devices removed". The previous state is kept and
    the failure is reported, so a temporary backend glitch cannot fake a disconnect.
    """

    def __init__(self, usb: UsbManager) -> None:
        self._usb = usb
        self._known: dict[str, UsbDevice] = {}

    @property
    def known_devices(self) -> tuple[UsbDevice, ...]:
        """Devices present in the last successful scan."""
        return tuple(self._known.values())

    def poll(self) -> tuple[UsbScanResult, ConnectionChange]:
        """Scan once and return the result together with what changed."""
        result = self._usb.scan()
        if not result.success:
            return result, ConnectionChange()

        current = {d.key: d for d in result.devices}
        arrived = tuple(d for k, d in current.items() if k not in self._known)
        removed = tuple(d for k, d in self._known.items() if k not in current)
        self._known = current

        for device in arrived:
            log.info("USB device connected", extra={"ctx": device.to_dict()})
        for device in removed:
            log.info("USB device disconnected", extra={"ctx": device.to_dict()})
        return result, ConnectionChange(arrived=arrived, removed=removed)
