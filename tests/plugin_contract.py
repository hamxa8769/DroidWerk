"""Reusable plugin contract checks: the plugin testing framework.

Any plugin author can run ``assert_plugin_contract(PLUGIN)`` to verify that a plugin follows
the shared interface: structured results, honest scope, explained unsupported operations and
no exceptions for ordinary inputs.
"""

from __future__ import annotations

from app.core.android_service import AndroidIdentity
from plugins.base.interface import PLUGIN_KINDS, DevicePlugin, PluginResult

SAMPLE_IDENTITIES = (
    None,
    AndroidIdentity(serial="S", source="adb", state="unauthorized"),
    AndroidIdentity(
        serial="S",
        source="adb",
        state="device",
        manufacturer="Nobody",
        model="X1",
        chipset="platform unknown",
    ),
    AndroidIdentity(serial="S", source="fastboot", state="fastboot", codename="x"),
)


def assert_result(result: object, operation_hint: str = "") -> PluginResult:
    """Every plugin method must return a PluginResult with a message."""
    assert isinstance(result, PluginResult), f"{operation_hint}: not a PluginResult"
    assert result.message, f"{operation_hint}: empty message"
    if not result.success:
        assert result.error or result.message, f"{operation_hint}: failure without explanation"
    as_dict = result.to_dict()
    for key in ("success", "operation", "message", "error", "manufacturer", "model"):
        assert key in as_dict
    return result


def assert_plugin_contract(plugin: DevicePlugin) -> None:
    """Exercise every interface method with ordinary and edge-case inputs."""
    meta = plugin.metadata
    assert meta.name and meta.version and meta.kind in PLUGIN_KINDS
    assert assert_result(plugin.initialize(), "initialize").success

    devices = assert_result(plugin.get_supported_devices(), "get_supported_devices")
    assert devices.data.get("tested_models") == [], "untested model support must not be claimed"

    ops = assert_result(plugin.get_supported_operations(), "get_supported_operations")
    for item in ops.data.get("unsupported", []):
        for field in ("name", "reason", "documentation_required", "alternatives"):
            assert item.get(field), f"unsupported operation lacks {field}"

    for identity in SAMPLE_IDENTITIES:
        ctx = {"identity": identity}
        assert_result(plugin.detect_device(ctx), "detect_device")
        assert_result(plugin.get_device_information(ctx), "get_device_information")
        assert_result(plugin.check_compatibility(ctx), "check_compatibility")
        assert_result(plugin.get_diagnostic_information(ctx), "get_diagnostic_information")

    refused = assert_result(
        plugin.execute_supported_operation("frp-removal", {}), "execute unsupported"
    )
    assert not refused.success, "unknown operations must be refused"
    assert assert_result(plugin.shutdown(), "shutdown").success
