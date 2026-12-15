"""Xiaomi, Redmi and POCO devices: manufacturer plugin."""

from plugins.base.interface import PluginMetadata, UnsupportedOperation
from plugins.base.manufacturer import ManufacturerPlugin


class XiaomiPlugin(ManufacturerPlugin):
    """Xiaomi, Redmi and POCO devices."""

    metadata = PluginMetadata(
        name="xiaomi",
        version="1.0.0",
        kind="manufacturer",
        manufacturer="Xiaomi",
        description="Xiaomi, Redmi and POCO devices",
    )
    brands = ("xiaomi", "redmi", "poco")
    usb_vendor_ids = ("2717",)
    guide_key = "xiaomi"
    operations = ("reboot:system", "reboot:recovery", "reboot:bootloader")
    unsupported = (
        UnsupportedOperation(
            "Fastboot ROM flashing",
            "Xiaomi fastboot ROM layouts and flashing scripts are device-specific and not "
            "documented by Xiaomi for third-party tools.",
            "Xiaomi's official flashing documentation for each device.",
            "System update in Settings, or an official Xiaomi service centre.",
        ),
    )
    notes = ()


PLUGIN = XiaomiPlugin()
