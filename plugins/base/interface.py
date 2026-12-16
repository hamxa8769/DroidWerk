"""Shared contract for manufacturer and chipset plugins.

Plugins live in ``plugins/<name>/plugin.py`` and expose a module-level ``PLUGIN`` instance.
:class:`app.core.plugin_manager.PluginManager` loads each one in isolation, validates its
metadata and never lets a failing plugin crash the application.

Every method returns a :class:`PluginResult`, never raises for expected failures, and must not
claim success without verifying the result on the device.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any

#: Interface version the core understands. Plugins declaring another version are rejected.
PLUGIN_API_VERSION = 1
PLUGIN_KINDS = ("manufacturer", "chipset")


@dataclass(frozen=True)
class PluginMetadata:
    """Static description validated by the plugin manager before loading."""

    name: str
    version: str
    kind: str = "manufacturer"
    manufacturer: str | None = None
    chipset: str | None = None
    api_version: int = PLUGIN_API_VERSION
    description: str = ""


@dataclass(frozen=True)
class UnsupportedOperation:
    """An operation the plugin deliberately does not provide, and why."""

    name: str
    reason: str
    documentation_required: str
    alternatives: str


@dataclass(frozen=True)
class PluginResult:
    """Structured result returned by every plugin method."""

    success: bool
    operation: str
    message: str
    manufacturer: str | None = None
    model: str | None = None
    error: str | None = None
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Plain dictionary in the shape documented in the project specification."""
        return asdict(self)

    @classmethod
    def unsupported(cls, operation: str, reason: str) -> PluginResult:
        """Standard result for an operation this plugin does not provide."""
        return cls(success=False, operation=operation, message="Not supported", error=reason)


class DevicePlugin(ABC):
    """Base class every manufacturer or chipset plugin implements."""

    metadata: PluginMetadata

    @abstractmethod
    def initialize(self) -> PluginResult:
        """Prepare resources. Called once after loading."""

    @abstractmethod
    def get_supported_devices(self) -> PluginResult:
        """List models with documented, tested support."""

    @abstractmethod
    def detect_device(self, context: dict[str, Any]) -> PluginResult:
        """Decide whether this plugin handles the connected device."""

    @abstractmethod
    def get_device_information(self, context: dict[str, Any]) -> PluginResult:
        """Read identity information (read-only)."""

    @abstractmethod
    def check_compatibility(self, context: dict[str, Any]) -> PluginResult:
        """Validate a device and a firmware package against each other."""

    @abstractmethod
    def get_supported_operations(self) -> PluginResult:
        """List operations this plugin can perform, with their risk level."""

    @abstractmethod
    def execute_supported_operation(self, operation: str, context: dict[str, Any]) -> PluginResult:
        """Run one supported operation after all safety checks have passed."""

    @abstractmethod
    def get_diagnostic_information(self, context: dict[str, Any]) -> PluginResult:
        """Return diagnostic data for reports."""

    @abstractmethod
    def shutdown(self) -> PluginResult:
        """Release resources."""
