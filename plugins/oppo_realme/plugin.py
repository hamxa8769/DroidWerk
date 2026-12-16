"""OPPO and realme devices: manufacturer plugin."""

from plugins.base.interface import PluginMetadata, UnsupportedOperation
from plugins.base.manufacturer import ManufacturerPlugin


class OppoRealmePlugin(ManufacturerPlugin):
    """OPPO and realme devices."""

    metadata = PluginMetadata(
        name="oppo_realme",
        version="1.0.0",
        kind="manufacturer",
        manufacturer="OPPO / realme",
        description="OPPO and realme devices",
    )
    brands = ("oppo", "realme")
    usb_vendor_ids = ("22D9",)
    guide_key = "oppo_realme"
    operations = ("reboot:system", "reboot:recovery")
    unsupported = (
        UnsupportedOperation(
            "Firmware flashing",
            "OPPO/realme service firmware formats and tools are restricted to authorised service "
            "centres.",
            "OPPO / realme service documentation (not public).",
            "Local update in Settings or an authorised service centre.",
        ),
    )
    notes = ()


PLUGIN = OppoRealmePlugin()
