"""Base class for chipset engines.

Chipset engines identify the platform (from ``ro.soc.*`` / ``ro.board.platform`` or a USB
vendor ID hint) and explain the platform's low-level service modes. They offer **no
low-level operations**: those modes need manufacturer-signed programmers or authorised service
tools, and their protocols are not publicly documented. Each engine says so explicitly, with
the legitimate alternatives.
"""

from __future__ import annotations

import re
from typing import Any

from app.core.android_service import AndroidIdentity
from plugins.base.interface import (
    DevicePlugin,
    PluginMetadata,
    PluginResult,
    UnsupportedOperation,
)


class ChipsetPlugin(DevicePlugin):
    """Configure via class attributes."""

    metadata: PluginMetadata
    #: Lowercase substrings matched against ``ro.soc.manufacturer`` / chipset text.
    soc_names: tuple[str, ...] = ()
    #: Regex matched against ``ro.board.platform`` (lowercase).
    platform_pattern: str = r"^$"
    usb_vendor_ids: tuple[str, ...] = ()
    service_modes: dict[str, str] = {}  # noqa: RUF012 - read-only class configuration
    unsupported: tuple[UnsupportedOperation, ...] = ()

    def initialize(self) -> PluginResult:
        """Compile configuration."""
        try:
            self._platform = re.compile(self.platform_pattern)
        except re.error as exc:
            return PluginResult(False, "initialize", "Invalid platform pattern", error=str(exc))
        return PluginResult(
            True,
            "initialize",
            f"{self.metadata.name} ready",
            data={"chipset": self.metadata.chipset},
        )

    def shutdown(self) -> PluginResult:
        """Nothing to release."""
        return PluginResult(True, "shutdown", "Stopped")

    def matches_identity(self, identity: AndroidIdentity | None) -> bool:
        """True when the device-reported chipset belongs to this engine."""
        if identity is None or not identity.chipset:
            return False
        text = identity.chipset.lower()
        if any(name in text for name in self.soc_names):
            return True
        platform = text.removeprefix("platform ").strip()
        return bool(getattr(self, "_platform", re.compile(self.platform_pattern)).match(platform))

    def get_supported_devices(self) -> PluginResult:
        """Scope statement."""
        return PluginResult(
            True,
            "get_supported_devices",
            "Identification and guidance only",
            data={"scope": f"{self.metadata.chipset} platforms", "tested_models": []},
        )

    def detect_device(self, context: dict[str, Any]) -> PluginResult:
        """Match by reported SoC (confirmed) or USB vendor ID (hint)."""
        identity: AndroidIdentity | None = context.get("identity")
        if identity is not None and self.matches_identity(identity):
            return PluginResult(
                True,
                "device_detection",
                "Chipset reported by the device",
                data={"confidence": "confirmed", "chipset": identity.chipset},
            )
        usb = context.get("usb")
        if usb is not None and getattr(usb, "vendor_id", "").upper() in self.usb_vendor_ids:
            return PluginResult(
                True,
                "device_detection",
                "USB vendor ID matches (hint)",
                data={"confidence": "hint"},
            )
        return PluginResult(False, "device_detection", "Different chipset")

    def get_device_information(self, context: dict[str, Any]) -> PluginResult:
        """Chipset facts reported by the device."""
        identity: AndroidIdentity | None = context.get("identity")
        if identity is None or not identity.chipset:
            return PluginResult(False, "device_information", "Chipset not reported")
        return PluginResult(
            True, "device_information", identity.chipset, data={"chipset": identity.chipset}
        )

    def check_compatibility(self, context: dict[str, Any]) -> PluginResult:
        """Chipset engines do not judge firmware: manufacturer plugins and core rules do."""
        del context
        return PluginResult.unsupported(
            "check_compatibility", "Firmware compatibility is decided per device, not per chipset."
        )

    def get_supported_operations(self) -> PluginResult:
        """No operations; the explanations are the content."""
        return PluginResult(
            True,
            "get_supported_operations",
            "No low-level operations",
            data={"supported": [], "unsupported": [u.__dict__ for u in self.unsupported]},
        )

    def execute_supported_operation(self, operation: str, context: dict[str, Any]) -> PluginResult:
        """Always unsupported, with the reason."""
        del context
        reason = next(
            (u.reason for u in self.unsupported if u.name == operation),
            "Chipset engines provide identification and guidance only.",
        )
        return PluginResult.unsupported(operation, reason)

    def get_diagnostic_information(self, context: dict[str, Any]) -> PluginResult:
        """What each low-level service mode means and what to do."""
        del context
        return PluginResult(
            True,
            "diagnostic_information",
            f"{self.metadata.chipset} modes",
            data={"service_modes": dict(self.service_modes)},
        )
