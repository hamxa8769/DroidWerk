"""USB vendor IDs and Windows interface-name hints for Android-related hardware.

These tables produce **hints only**. A USB vendor ID says who made the USB interface, which is
often the chipset vendor rather than the phone brand (many Tecno, Infinix and other MediaTek
phones enumerate with MediaTek's ID). Confirmed manufacturer and model identification needs
ADB or Fastboot, which arrives in Phase 2.

Sources: the public USB ID repository (http://www.linux-usb.org/usb.ids) and the vendor list
in Google's Android developer documentation for OEM USB drivers.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class VendorKind(StrEnum):
    """Whether a vendor ID usually identifies the phone brand or the chipset maker."""

    OEM = "oem"
    CHIPSET = "chipset"


@dataclass(frozen=True)
class VendorInfo:
    """Description of one USB vendor ID."""

    vendor_id: str
    name: str
    kind: VendorKind


_VENDORS: tuple[VendorInfo, ...] = (
    VendorInfo("04E8", "Samsung", VendorKind.OEM),
    VendorInfo("18D1", "Google", VendorKind.OEM),
    VendorInfo("2717", "Xiaomi", VendorKind.OEM),
    VendorInfo("22B8", "Motorola", VendorKind.OEM),
    VendorInfo("2A70", "OnePlus", VendorKind.OEM),
    VendorInfo("22D9", "OPPO / realme", VendorKind.OEM),
    VendorInfo("2D95", "vivo", VendorKind.OEM),
    VendorInfo("12D1", "Huawei", VendorKind.OEM),
    VendorInfo("1004", "LG", VendorKind.OEM),
    VendorInfo("0FCE", "Sony", VendorKind.OEM),
    VendorInfo("0BB4", "HTC", VendorKind.OEM),
    VendorInfo("17EF", "Lenovo", VendorKind.OEM),
    VendorInfo("19D2", "ZTE", VendorKind.OEM),
    VendorInfo("0B05", "ASUS", VendorKind.OEM),
    VendorInfo("2A45", "Meizu", VendorKind.OEM),
    VendorInfo("2E04", "HMD (Nokia)", VendorKind.OEM),
    VendorInfo("0E8D", "MediaTek", VendorKind.CHIPSET),
    VendorInfo("05C6", "Qualcomm", VendorKind.CHIPSET),
    VendorInfo("1782", "Unisoc (Spreadtrum)", VendorKind.CHIPSET),
)

ANDROID_VENDORS: dict[str, VendorInfo] = {v.vendor_id: v for v in _VENDORS}

#: Apple's USB vendor ID. iOS devices are handled by a separate read-only path (see
#: ``app/communication/ios_manager.py``), so this is kept out of the Android vendor table.
APPLE_VENDOR_ID = "05AC"


def is_apple_vendor(vendor_id: str) -> bool:
    """True when the 4-hex-digit vendor ID is Apple (an iPhone/iPad/iPod)."""
    return vendor_id.upper() == APPLE_VENDOR_ID


class ModeHint(StrEnum):
    """Connection mode suggested by the Windows device name. Not a verified mode."""

    ADB = "adb"
    FASTBOOT = "fastboot"
    MTP = "mtp"
    MODEM = "modem"
    MTK_PRELOADER = "mtk_preloader"
    QUALCOMM_EDL = "qualcomm_edl"
    UNKNOWN = "unknown"


# Ordered: the first matching substring wins. Matching is case-insensitive.
_MODE_PATTERNS: tuple[tuple[str, ModeHint], ...] = (
    ("bootloader interface", ModeHint.FASTBOOT),
    ("fastboot", ModeHint.FASTBOOT),
    ("adb interface", ModeHint.ADB),
    ("qdloader 9008", ModeHint.QUALCOMM_EDL),
    ("preloader", ModeHint.MTK_PRELOADER),
    ("modem", ModeHint.MODEM),
    ("mtp", ModeHint.MTP),
)


def vendor_for(vendor_id: str) -> VendorInfo | None:
    """Look up a 4-hex-digit vendor ID (case-insensitive)."""
    return ANDROID_VENDORS.get(vendor_id.upper())


def mode_hint_for(names: list[str]) -> ModeHint:
    """Suggest a connection mode from the device and interface names Windows reports."""
    lowered = [n.lower() for n in names if n]
    for pattern, mode in _MODE_PATTERNS:
        if any(pattern in name for name in lowered):
            return mode
    return ModeHint.UNKNOWN
