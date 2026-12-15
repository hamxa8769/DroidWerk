"""Device coordination service.

Combines USB polling with persistence: every newly connected Android-candidate device is
recorded once per connection in the ``devices`` table, without its serial number.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.communication.connection_monitor import ConnectionChange, ConnectionMonitor
from app.communication.usb_manager import UsbDevice, UsbScanResult
from app.communication.usb_vendors import VendorKind
from app.core.logging_config import get_logger
from app.database.database import DatabaseError
from app.database.models import DeviceRecord, utc_now
from app.database.repositories import DeviceRepository

log = get_logger("devices")


@dataclass(frozen=True)
class RefreshOutcome:
    """Everything the UI needs after one refresh."""

    scan: UsbScanResult
    change: ConnectionChange
    recorded: int
    storage_error: str | None = None


def device_record_from_usb(device: UsbDevice) -> DeviceRecord:
    """Translate a USB sighting into a history record using only hint-level facts.

    The model, Android version and build number stay empty because USB descriptors cannot
    provide them reliably. Phase 2 fills them from ADB/Fastboot.
    """
    vendor = device.vendor
    manufacturer = vendor.name if vendor and vendor.kind is VendorKind.OEM else None
    chipset = vendor.name if vendor and vendor.kind is VendorKind.CHIPSET else None
    return DeviceRecord(
        id=None,
        manufacturer=manufacturer,
        model=None,
        chipset=chipset,
        android_version=None,
        build_number=None,
        connection_mode=f"usb:{device.mode_hint.value}",
        detected_at=utc_now(),
    )


class DeviceManager:
    """Refresh the device list and record new Android-candidate arrivals."""

    def __init__(self, monitor: ConnectionMonitor, devices: DeviceRepository) -> None:
        self._monitor = monitor
        self._devices = devices

    def refresh(self) -> RefreshOutcome:
        """Poll USB once, persist new Android arrivals and return the outcome.

        A database failure is reported in ``storage_error`` and does not hide the scan result.
        """
        scan, change = self._monitor.poll()
        recorded = 0
        storage_error = None
        for device in change.arrived:
            if not device.is_android_candidate:
                continue
            try:
                self._devices.add(device_record_from_usb(device))
                recorded += 1
            except DatabaseError as exc:
                storage_error = str(exc)
                log.error("Could not record device sighting", extra={"ctx": {"error": str(exc)}})
        return RefreshOutcome(
            scan=scan, change=change, recorded=recorded, storage_error=storage_error
        )
