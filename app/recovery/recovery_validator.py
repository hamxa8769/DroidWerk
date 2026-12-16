"""Ownership confirmation and prerequisite checks before recovery operations."""

from __future__ import annotations

from dataclasses import dataclass

from app.core.android_service import AndroidIdentity, AndroidService

#: (key, statement the user must confirm)
ATTESTATIONS: tuple[tuple[str, str], ...] = (
    ("owner", "I own this device or am authorised by its owner to service it."),
    ("backup", "I have backed up my data, or I accept that it may be lost."),
    ("power", "The device is charged above 50 % and connected directly to the PC."),
)


@dataclass(frozen=True)
class Precheck:
    """One prerequisite and whether it passed."""

    name: str
    passed: bool | None  # None = could not be checked
    detail: str


def check_battery(
    identity: AndroidIdentity | None, android: AndroidService | None, minimum: int = 50
) -> Precheck:
    """Read the battery level over adb when possible (read-only ``dumpsys battery``)."""
    if identity is None or android is None or android.adb is None:
        return Precheck("Battery", None, "Cannot be read: confirm it manually.")
    if identity.source != "adb" or identity.state != "device":
        return Precheck(
            "Battery", None, f"Not readable in {identity.state} mode: confirm manually."
        )
    try:
        level = android.adb.battery_level(identity.serial)
    except Exception as exc:  # never block on a diagnostic read
        return Precheck("Battery", None, f"Could not read battery: {exc}")
    if level is None:
        return Precheck("Battery", None, "Battery level not reported: confirm manually.")
    return Precheck(
        "Battery", level >= minimum, f"{level} % (minimum {minimum} % for recovery operations)"
    )


def missing_attestations(given: dict[str, bool], required: tuple[str, ...]) -> list[str]:
    """Statements from :data:`ATTESTATIONS` that are required but not confirmed."""
    return [text for key, text in ATTESTATIONS if key in required and not given.get(key)]
