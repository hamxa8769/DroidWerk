"""Compatibility checks between a firmware package and a connected device.

Rules:

* Compatibility is **never assumed**. Without facts on both sides the result is ``UNKNOWN``,
  and the UI treats that as "do not install".
* A device-codename mismatch is ``INCOMPATIBLE``.
* An older package (by build timestamp or security patch) is flagged as a **downgrade**.
  DroidWerk never downgrades automatically, because downgrades can wipe data and anti-rollback
  protection can make a device unbootable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum

from app.core.android_service import AndroidIdentity
from app.firmware.firmware_parser import DataImpact, FirmwareMetadata, PackageFormat


class CompatibilityStatus(StrEnum):
    """Overall verdict."""

    COMPATIBLE = "compatible"
    INCOMPATIBLE = "incompatible"
    UNKNOWN = "unknown"


class CheckStatus(StrEnum):
    """Result of one check."""

    PASS = "pass"
    FAIL = "fail"
    WARN = "warn"
    UNKNOWN = "unknown"
    INFO = "info"


@dataclass(frozen=True)
class CompatibilityCheck:
    """One line of the compatibility report."""

    name: str
    status: CheckStatus
    detail: str


@dataclass(frozen=True)
class CompatibilityReport:
    """Verdict plus the evidence behind it."""

    status: CompatibilityStatus
    checks: tuple[CompatibilityCheck, ...] = ()
    downgrade: bool | None = None
    warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def summary(self) -> str:
        """One-line description for the UI."""
        text = {
            CompatibilityStatus.COMPATIBLE: "Compatible with the connected device",
            CompatibilityStatus.INCOMPATIBLE: "Not compatible with the connected device",
            CompatibilityStatus.UNKNOWN: "Compatibility cannot be confirmed",
        }[self.status]
        if self.downgrade:
            text += " · DOWNGRADE"
        return text


def _fmt_ts(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=UTC).strftime("%Y-%m-%d")


def check_compatibility(
    metadata: FirmwareMetadata, identity: AndroidIdentity | None
) -> CompatibilityReport:
    """Compare package metadata against a device identity."""
    checks: list[CompatibilityCheck] = []
    warnings: list[str] = []

    if metadata.data_impact is DataImpact.WIPES:
        warnings.append("Installing this package erases all user data on the device.")
    elif metadata.data_impact is DataImpact.UNKNOWN:
        warnings.append(
            "The package does not state whether user data is preserved: assume it is erased."
        )
    warnings.extend(metadata.notes)

    if identity is None:
        checks.append(
            CompatibilityCheck("Device", CheckStatus.UNKNOWN, "No identified device is connected.")
        )
        return CompatibilityReport(
            CompatibilityStatus.UNKNOWN, tuple(checks), None, tuple(warnings)
        )

    # --- Device codename
    device_code = (identity.codename or "").lower()
    package_devices = [d.lower() for d in metadata.devices]
    if not package_devices:
        checks.append(
            CompatibilityCheck(
                "Device codename", CheckStatus.UNKNOWN, "The package does not name a target device."
            )
        )
    elif not device_code:
        checks.append(
            CompatibilityCheck(
                "Device codename", CheckStatus.UNKNOWN, "The device did not report its codename."
            )
        )
    elif device_code in package_devices:
        checks.append(
            CompatibilityCheck(
                "Device codename", CheckStatus.PASS, f"Package targets '{identity.codename}'."
            )
        )
    else:
        checks.append(
            CompatibilityCheck(
                "Device codename",
                CheckStatus.FAIL,
                f"Package targets {', '.join(metadata.devices)}; device is '{identity.codename}'.",
            )
        )

    # --- Manufacturer
    maker = (identity.manufacturer or identity.brand or "").lower()
    if metadata.manufacturer and maker:
        same = metadata.manufacturer.lower() in maker or maker in metadata.manufacturer.lower()
        checks.append(
            CompatibilityCheck(
                "Manufacturer",
                CheckStatus.PASS if same else CheckStatus.FAIL,
                f"Package: {metadata.manufacturer} · device: {identity.manufacturer or maker}",
            )
        )

    # --- Downgrade
    downgrade: bool | None = None
    if metadata.timestamp and identity.build_utc:
        downgrade = metadata.timestamp < identity.build_utc
        checks.append(
            CompatibilityCheck(
                "Build date",
                CheckStatus.WARN if downgrade else CheckStatus.PASS,
                f"Package {_fmt_ts(metadata.timestamp)} · installed {_fmt_ts(identity.build_utc)}",
            )
        )
    elif metadata.security_patch and identity.security_patch:
        downgrade = metadata.security_patch < identity.security_patch
        checks.append(
            CompatibilityCheck(
                "Security patch",
                CheckStatus.WARN if downgrade else CheckStatus.PASS,
                f"Package {metadata.security_patch} · installed {identity.security_patch}",
            )
        )
    else:
        checks.append(
            CompatibilityCheck(
                "Version", CheckStatus.UNKNOWN, "Not enough data to compare versions."
            )
        )
    if downgrade:
        warnings.append(
            "This is a downgrade. DroidWerk never downgrades automatically: anti-rollback "
            "protection can make the device unbootable and data is usually erased."
        )

    # --- Requirements that need the device's own tools
    if metadata.format is PackageFormat.ANDROID_OTA and metadata.requirements.get("pre-build"):
        checks.append(
            CompatibilityCheck(
                "Source build",
                CheckStatus.INFO,
                "Incremental OTA: the device must be on the exact source build.",
            )
        )
    if metadata.requirements.get("version-bootloader"):
        checks.append(
            CompatibilityCheck(
                "Bootloader",
                CheckStatus.INFO,
                f"Package requires bootloader {metadata.requirements['version-bootloader']} "
                f"(device: {identity.bootloader_version or 'not reported'}).",
            )
        )

    if any(c.status is CheckStatus.FAIL for c in checks):
        status = CompatibilityStatus.INCOMPATIBLE
    elif any(c.name == "Device codename" and c.status is CheckStatus.PASS for c in checks):
        status = CompatibilityStatus.COMPATIBLE
    else:
        status = CompatibilityStatus.UNKNOWN
    return CompatibilityReport(status, tuple(checks), downgrade, tuple(warnings))
