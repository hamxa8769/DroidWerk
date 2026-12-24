"""Device coordination service.

Each refresh polls the USB bus and, when platform-tools are available, ADB and Fastboot.
New sightings are recorded in the ``devices`` table without serial numbers:

* a **confirmed** row (model, Android version, build) when ADB or Fastboot identified it;
* otherwise a **hint** row for an Android-candidate USB device (vendor only).

A USB device whose serial matches an ADB/Fastboot identity is not recorded twice.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.communication.connection_monitor import ConnectionChange, ConnectionMonitor
from app.communication.ios_manager import AppleIdentity, AppleService
from app.communication.usb_manager import UsbDevice, UsbScanResult
from app.communication.usb_vendors import VendorKind
from app.core.android_service import AndroidIdentity, AndroidPollResult, AndroidService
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
    android: AndroidPollResult | None = None
    apple: tuple[AppleIdentity, ...] = ()

    @property
    def identities(self) -> tuple[AndroidIdentity, ...]:
        """Confirmed identities from this refresh (empty without platform-tools)."""
        return self.android.identities if self.android else ()

    def identity_for(self, device: UsbDevice) -> AndroidIdentity | None:
        """The ADB/Fastboot identity whose serial matches this USB device, if any."""
        if not device.serial:
            return None
        return next((i for i in self.identities if i.serial == device.serial), None)


def device_record_from_usb(device: UsbDevice) -> DeviceRecord:
    """Translate a USB sighting into a history record using only hint-level facts.

    The model, Android version and build number stay empty because USB descriptors cannot
    provide them reliably.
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


def device_record_from_identity(identity: AndroidIdentity) -> DeviceRecord:
    """Translate a confirmed identity into a history record (fields come from the device)."""
    return DeviceRecord(
        id=None,
        manufacturer=identity.manufacturer or identity.brand,
        model=identity.model or identity.codename,
        chipset=identity.chipset,
        android_version=identity.android_version,
        build_number=identity.build_display or identity.build_id or identity.bootloader_version,
        connection_mode=identity.connection_mode,
        detected_at=utc_now(),
    )


def device_record_from_apple(identity: AppleIdentity) -> DeviceRecord:
    """Translate a confirmed iOS identity into a history record (no serial/UDID stored)."""
    from app.communication.ios_manager import marketing_name

    return DeviceRecord(
        id=None,
        manufacturer="Apple",
        model=marketing_name(identity.product_type) or identity.name,
        chipset=identity.cpu_architecture,
        android_version=identity.os_summary,
        build_number=identity.build_version,
        connection_mode="ios",
        detected_at=utc_now(),
    )


def _worth_recording(identity: AndroidIdentity) -> bool:
    """Record identities that carry facts, not transient states such as ``unauthorized``."""
    if identity.source == "fastboot":
        return True
    return identity.model is not None and identity.error is None


class DeviceManager:
    """Refresh USB and Android identification and record new sightings."""

    def __init__(
        self,
        monitor: ConnectionMonitor,
        devices: DeviceRepository,
        android: AndroidService | None = None,
        apple: AppleService | None = None,
    ) -> None:
        self._monitor = monitor
        self._devices = devices
        self._android = android
        self._apple = apple
        self._seen_apple: set[str] = set()

    @property
    def android(self) -> AndroidService | None:
        """The active ADB/Fastboot service, if platform-tools were found."""
        return self._android

    @property
    def apple(self) -> AppleService | None:
        """The iOS (libimobiledevice) service, if its tools were found."""
        return self._apple

    def set_android_service(self, android: AndroidService | None) -> None:
        """Swap the ADB/Fastboot service (after the platform-tools folder changes)."""
        self._android = android

    def refresh(self) -> RefreshOutcome:
        """Poll USB (and ADB/Fastboot), persist new sightings and return the outcome.

        A database failure is reported in ``storage_error`` and never hides the scan result.
        """
        scan, change = self._monitor.poll()
        android = self._android.poll() if self._android is not None else None
        apple = tuple(self._apple.poll()) if self._apple is not None else ()

        to_record: list[DeviceRecord] = []
        confirmed_serials = {i.serial for i in (android.identities if android else ())}
        if android is not None:
            to_record += [
                device_record_from_identity(i) for i in android.arrived if _worth_recording(i)
            ]
        for ios in apple:
            if ios.error is None and ios.udid not in self._seen_apple:
                self._seen_apple.add(ios.udid)
                to_record.append(device_record_from_apple(ios))
        present_udids = {i.udid for i in apple}
        self._seen_apple &= present_udids  # forget devices that have been unplugged
        to_record += [
            device_record_from_usb(d)
            for d in change.arrived
            if d.is_android_candidate and d.serial not in confirmed_serials
        ]

        recorded = 0
        storage_error = None
        for record in to_record:
            try:
                self._devices.add(record)
                recorded += 1
            except DatabaseError as exc:
                storage_error = str(exc)
                log.error("Could not record device sighting", extra={"ctx": {"error": str(exc)}})
        return RefreshOutcome(
            scan=scan,
            change=change,
            recorded=recorded,
            storage_error=storage_error,
            android=android,
            apple=apple,
        )
