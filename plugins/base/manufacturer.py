"""Data-driven base class for manufacturer plugins.

A manufacturer plugin recognises its devices (by the brand Android reports, or a USB vendor ID
hint), offers the documented operations that work on that brand, and explains every
operation it does not support: why, which official documentation would be required, and what
the legitimate alternative is.

Operations are never executed directly. ``execute_supported_operation`` hands them to the
core :class:`~app.core.operation_manager.OperationManager`, so every plugin action passes the
same 10-step safety workflow.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.core.android_service import AndroidIdentity
from app.core.operation_manager import DeviceOperation, OperationContext, OperationManager
from app.firmware.compatibility import check_compatibility
from app.firmware.firmware_parser import FirmwareMetadata
from app.recovery.official_recovery import GUIDES
from app.recovery.operations import FactoryImageFlashPlan, OtaSideloadPlan, RebootOperation
from plugins.base.interface import (
    DevicePlugin,
    PluginMetadata,
    PluginResult,
    UnsupportedOperation,
)

OperationFactory = Callable[[], DeviceOperation]

#: Every operation a plugin may offer, by key.
OPERATION_FACTORIES: dict[str, OperationFactory] = {
    "reboot:system": lambda: RebootOperation("system"),
    "reboot:recovery": lambda: RebootOperation("recovery"),
    "reboot:bootloader": lambda: RebootOperation("bootloader"),
    "reboot:fastbootd": lambda: RebootOperation("fastbootd"),
    "plan:factory-image": FactoryImageFlashPlan,
    "plan:ota-sideload": OtaSideloadPlan,
}

COMMON_UNSUPPORTED: tuple[UnsupportedOperation, ...] = (
    UnsupportedOperation(
        "FRP / account lock removal",
        "Factory Reset Protection and manufacturer account locks are anti-theft protections. "
        "Removing them without the owner's credentials is not supported.",
        "Not applicable: no manufacturer authorises third-party removal.",
        "Google Account Recovery, the original owner, or the manufacturer with proof of purchase.",
    ),
    UnsupportedOperation(
        "IMEI or modem identity changes",
        "Altering device identity is illegal in many countries and is never supported.",
        "Not applicable.",
        "Authorised service centre for genuine modem/EFS repairs.",
    ),
)


class ManufacturerPlugin(DevicePlugin):
    """Configure via class attributes; no method needs overriding for typical brands."""

    metadata: PluginMetadata
    #: Lowercase substrings matched against ``ro.product.manufacturer`` / ``ro.product.brand``.
    brands: tuple[str, ...] = ()
    #: USB vendor IDs used only as a detection *hint* when ADB is unavailable.
    usb_vendor_ids: tuple[str, ...] = ()
    guide_key: str = "generic"
    operations: tuple[str, ...] = ("reboot:system", "reboot:recovery")
    unsupported: tuple[UnsupportedOperation, ...] = ()
    notes: tuple[str, ...] = ()

    def __init__(self) -> None:
        self._initialised = False

    # ------------------------------------------------------------------ lifecycle
    def initialize(self) -> PluginResult:
        """Validate configuration."""
        unknown = [op for op in self.operations if op not in OPERATION_FACTORIES]
        if unknown:
            return PluginResult(
                False,
                "initialize",
                "Invalid configuration",
                error=f"Unknown operations: {', '.join(unknown)}",
            )
        self._initialised = True
        return PluginResult(
            True,
            "initialize",
            f"{self.metadata.name} ready",
            manufacturer=self.metadata.manufacturer,
        )

    def shutdown(self) -> PluginResult:
        """Nothing to release."""
        self._initialised = False
        return PluginResult(True, "shutdown", "Stopped")

    # ------------------------------------------------------------------ detection
    def matches_identity(self, identity: AndroidIdentity | None) -> bool:
        """True when the device-reported brand belongs to this plugin."""
        if identity is None:
            return False
        reported = f"{identity.manufacturer or ''} {identity.brand or ''}".lower()
        return any(b in reported for b in self.brands)

    def get_supported_devices(self) -> PluginResult:
        """Scope statement. No per-model support is claimed without testing."""
        return PluginResult(
            True,
            "get_supported_devices",
            "Brand-level support",
            manufacturer=self.metadata.manufacturer,
            data={
                "scope": f"Devices that report brand {', '.join(self.brands)} over ADB/Fastboot",
                "tested_models": [],
                "note": "No model-specific support is claimed until it has been tested.",
            },
        )

    def detect_device(self, context: dict[str, Any]) -> PluginResult:
        """Match by reported brand (confirmed) or USB vendor ID (hint)."""
        identity: AndroidIdentity | None = context.get("identity")
        usb = context.get("usb")
        if self.matches_identity(identity):
            assert identity is not None
            return PluginResult(
                True,
                "device_detection",
                "Brand confirmed by the device",
                manufacturer=self.metadata.manufacturer,
                model=identity.model,
                data={"confidence": "confirmed"},
            )
        if usb is not None and getattr(usb, "vendor_id", "").upper() in self.usb_vendor_ids:
            return PluginResult(
                True,
                "device_detection",
                "USB vendor ID matches (hint)",
                manufacturer=self.metadata.manufacturer,
                data={"confidence": "hint"},
            )
        return PluginResult(False, "device_detection", "Not a device for this plugin")

    def get_device_information(self, context: dict[str, Any]) -> PluginResult:
        """Identity facts reported by the device (nothing is inferred)."""
        identity: AndroidIdentity | None = context.get("identity")
        if identity is None:
            return PluginResult(
                False,
                "device_information",
                "No identified device",
                error="Connect the device with USB debugging enabled.",
            )
        data = {
            "model": identity.model,
            "codename": identity.codename,
            "android": identity.android_version,
            "security_patch": identity.security_patch,
            "build": identity.build_display or identity.build_id,
            "chipset": identity.chipset,
            "bootloader_unlocked": identity.bootloader_unlocked,
        }
        return PluginResult(
            True,
            "device_information",
            identity.display_name,
            manufacturer=identity.manufacturer,
            model=identity.model,
            data={k: v for k, v in data.items() if v is not None},
        )

    def check_compatibility(self, context: dict[str, Any]) -> PluginResult:
        """Delegate to the core compatibility rules."""
        metadata: FirmwareMetadata | None = context.get("metadata")
        if metadata is None:
            return PluginResult(False, "check_compatibility", "No package", error="No metadata")
        report = check_compatibility(metadata, context.get("identity"))
        return PluginResult(
            report.status.value == "compatible",
            "check_compatibility",
            report.summary,
            data={
                "status": report.status.value,
                "downgrade": report.downgrade,
                "warnings": list(report.warnings),
            },
        )

    # ------------------------------------------------------------------ operations
    def supported_operation_objects(self) -> list[DeviceOperation]:
        """Fresh operation instances for the UI."""
        return [OPERATION_FACTORIES[key]() for key in self.operations]

    def get_supported_operations(self) -> PluginResult:
        """Supported and deliberately unsupported operations."""
        ops = self.supported_operation_objects()
        return PluginResult(
            True,
            "get_supported_operations",
            f"{len(ops)} supported operation(s)",
            manufacturer=self.metadata.manufacturer,
            data={
                "supported": [
                    {
                        "key": op.key,
                        "title": op.title,
                        "live": op.live_supported,
                        "data_loss": op.data_loss or "none",
                    }
                    for op in ops
                ],
                "unsupported": [u.__dict__ for u in (*self.unsupported, *COMMON_UNSUPPORTED)],
            },
        )

    def execute_supported_operation(self, operation: str, context: dict[str, Any]) -> PluginResult:
        """Run an operation through the core 10-step workflow.

        ``context`` needs ``manager`` (OperationManager), ``identity``, ``dry_run`` and
        ``confirm`` (callable receiving the plan). Optional: ``firmware``, ``attestations``.
        """
        if operation not in self.operations:
            reason = next(
                (u.reason for u in (*self.unsupported, *COMMON_UNSUPPORTED) if u.name == operation),
                "This plugin does not offer that operation.",
            )
            return PluginResult.unsupported(operation, reason)
        manager: OperationManager | None = context.get("manager")
        if manager is None:
            return PluginResult(False, operation, "No operation manager", error="Internal error")
        identity = context.get("identity")
        if identity is not None and not self.matches_identity(identity):
            return PluginResult(
                False,
                operation,
                "Device belongs to another manufacturer",
                error="Plugin/device mismatch",
            )
        outcome = manager.run(
            OPERATION_FACTORIES[operation](),
            OperationContext(
                identity=identity,
                dry_run=bool(context.get("dry_run", True)),
                firmware=context.get("firmware"),
                attestations=context.get("attestations", {}),
            ),
            confirm=context.get("confirm", lambda _plan: False),
        )
        return PluginResult(
            outcome.succeeded,
            operation,
            outcome.message,
            manufacturer=self.metadata.manufacturer,
            model=identity.model if identity else None,
            error=None if outcome.succeeded else outcome.status.value,
            data={"dry_run": outcome.dry_run, "operation_id": outcome.operation_id},
        )

    def get_diagnostic_information(self, context: dict[str, Any]) -> PluginResult:
        """Official recovery guide and brand notes."""
        guide = GUIDES[self.guide_key]
        return PluginResult(
            True,
            "diagnostic_information",
            guide.manufacturer,
            manufacturer=self.metadata.manufacturer,
            data={
                "recovery_keys": guide.recovery_keys,
                "bootloader_keys": guide.bootloader_keys,
                "official_tools": list(guide.official_tools),
                "notes": list(self.notes),
            },
        )
