"""Plugin contract (the loader itself is planned for Phase 5)."""

from __future__ import annotations

import pytest

from plugins.base.interface import DevicePlugin, PluginMetadata, PluginResult

REQUIRED_METHODS = {
    "initialize",
    "get_supported_devices",
    "detect_device",
    "get_device_information",
    "check_compatibility",
    "get_supported_operations",
    "execute_supported_operation",
    "get_diagnostic_information",
    "shutdown",
}


def test_interface_declares_every_required_method() -> None:
    assert set(DevicePlugin.__abstractmethods__) == REQUIRED_METHODS


def test_incomplete_plugin_cannot_be_instantiated() -> None:
    class Partial(DevicePlugin):
        metadata = PluginMetadata("partial", "0.0.1")

        def initialize(self) -> PluginResult:
            return PluginResult(True, "initialize", "ok")

    with pytest.raises(TypeError):
        Partial()  # type: ignore[abstract]


def test_result_shape_matches_specification() -> None:
    data = PluginResult(
        True,
        "device_detection",
        "Device detected successfully",
        manufacturer="Samsung",
        model="Example",
    ).to_dict()
    for key in ("success", "manufacturer", "model", "operation", "message", "error"):
        assert key in data
    assert data["error"] is None


def test_unsupported_helper() -> None:
    result = PluginResult.unsupported("flash", "No manufacturer documentation")
    assert not result.success and result.error == "No manufacturer documentation"


@pytest.mark.skip(reason="Plugin loader planned for Phase 5")
def test_failed_plugin_is_isolated() -> None:
    """Placeholder so the Phase 5 requirement stays visible in the test report."""
