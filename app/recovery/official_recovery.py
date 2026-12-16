"""Manufacturer-documented recovery routes.

Key combinations vary by model and generation, so every guide says so and points to the
manufacturer's support site for the exact model. Only official tools and service channels are
listed. Links are included only where the official address is stable and well known.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RecoveryGuide:
    """How to reach recovery/bootloader and which official tools exist."""

    manufacturer: str
    recovery_keys: str
    bootloader_keys: str
    official_tools: tuple[str, ...]
    factory_reset: tuple[str, ...]
    notes: tuple[str, ...] = ()


_RESET_FROM_RECOVERY = (
    "Back up anything you can first: a factory reset erases all user data.",
    "Enter recovery mode (see above).",
    "Use the volume keys to select 'Wipe data/factory reset' and Power to confirm.",
    "Select 'Reboot system now'.",
    "After the reset, sign in with the Google account that was on the device "
    "(Factory Reset Protection).",
)
_VARIES = "Exact key combinations vary by model: check the manufacturer's support page."

GUIDES: dict[str, RecoveryGuide] = {
    "google": RecoveryGuide(
        "Google Pixel",
        "Power off → hold Power + Volume Down → in the bootloader menu choose 'Recovery mode'.",
        "Power off → hold Power + Volume Down.",
        (
            "Android Flash Tool (browser): https://flash.android.com",
            "Factory images: https://developers.google.com/android/images",
            "Full OTA images: https://developers.google.com/android/ota",
        ),
        _RESET_FROM_RECOVERY,
        ("Flashing factory images requires an unlocked bootloader; OTA sideload does not.",),
    ),
    "samsung": RecoveryGuide(
        "Samsung Galaxy",
        "Power off → hold Volume Up + Side (Power) key. On some models connect a USB cable "
        "first; older models also need the Bixby/Home key.",
        "Download mode: power off → hold Volume Up + Volume Down and connect the USB cable.",
        (
            "Samsung Smart Switch (PC) for software updates and emergency recovery",
            "Samsung Members app → Support, or an authorised Samsung service centre",
        ),
        _RESET_FROM_RECOVERY,
        (_VARIES,),
    ),
    "xiaomi": RecoveryGuide(
        "Xiaomi / Redmi / POCO",
        "Power off → hold Power + Volume Up.",
        "Fastboot: power off → hold Power + Volume Down.",
        (
            "Updates: Settings → About phone → System update (official packages only)",
            "Official Xiaomi service centres",
        ),
        _RESET_FROM_RECOVERY,
        (_VARIES,),
    ),
    "motorola": RecoveryGuide(
        "Motorola",
        "Power off → hold Power + Volume Down → choose 'Recovery mode' in the bootloader menu.",
        "Power off → hold Power + Volume Down.",
        (
            "Motorola's official PC repair tool (Rescue and Smart Assistant / Software Fix)",
            "Motorola support and authorised service centres",
        ),
        _RESET_FROM_RECOVERY,
        (_VARIES,),
    ),
    "oneplus": RecoveryGuide(
        "OnePlus",
        "Power off → hold Power + Volume Down (on many models), then choose recovery.",
        "Power off → hold Power + Volume Up + Volume Down (varies by model).",
        (
            "Updates: Settings → System → System updates",
            "OnePlus support and authorised service centres",
        ),
        _RESET_FROM_RECOVERY,
        (_VARIES,),
    ),
    "oppo_realme": RecoveryGuide(
        "OPPO / realme",
        "Power off → hold Power + Volume Down.",
        "Not offered to users on most models.",
        (
            "Updates: Settings → Software update",
            "OPPO / realme authorised service centres",
        ),
        _RESET_FROM_RECOVERY,
        (_VARIES,),
    ),
    "vivo": RecoveryGuide(
        "vivo",
        "Power off → hold Power + Volume Up to open the Fastboot/Recovery menu.",
        "Same menu as recovery.",
        (
            "Updates: Settings → System update",
            "vivo authorised service centres",
        ),
        _RESET_FROM_RECOVERY,
        (_VARIES,),
    ),
    "tecno_infinix": RecoveryGuide(
        "Tecno / Infinix / itel",
        "Power off → hold Power + Volume Up.",
        "Not offered to users on most models.",
        (
            "Updates: Settings → System → System update",
            "Carlcare (official Transsion service network)",
        ),
        _RESET_FROM_RECOVERY,
        (_VARIES,),
    ),
    "generic": RecoveryGuide(
        "Other Android",
        "Usually: power off, then hold Power + Volume Up or Power + Volume Down.",
        "Usually: power off, then hold Power + Volume Down.",
        ("The manufacturer's official support site and authorised service centres",),
        _RESET_FROM_RECOVERY,
        (_VARIES,),
    ),
}

_ALIASES = {
    "google": "google",
    "samsung": "samsung",
    "xiaomi": "xiaomi",
    "redmi": "xiaomi",
    "poco": "xiaomi",
    "motorola": "motorola",
    "lenovo": "motorola",
    "oneplus": "oneplus",
    "oppo": "oppo_realme",
    "realme": "oppo_realme",
    "vivo": "vivo",
    "iqoo": "vivo",
    "tecno": "tecno_infinix",
    "infinix": "tecno_infinix",
    "itel": "tecno_infinix",
    "transsion": "tecno_infinix",
}


def guide_for(manufacturer: str | None) -> RecoveryGuide:
    """Best guide for a manufacturer or brand name (falls back to the generic guide)."""
    if manufacturer:
        name = manufacturer.lower()
        for alias, key in _ALIASES.items():
            if alias in name:
                return GUIDES[key]
    return GUIDES["generic"]
