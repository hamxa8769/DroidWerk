"""OnePlus devices: manufacturer plugin."""

from plugins.base.interface import PluginMetadata, UnsupportedOperation
from plugins.base.manufacturer import ManufacturerPlugin


class OnePlusPlugin(ManufacturerPlugin):
    """OnePlus devices."""

    metadata = PluginMetadata(
        name="oneplus",
        version="1.0.0",
        kind="manufacturer",
        manufacturer="OnePlus",
        description="OnePlus devices",
    )
    brands = ("oneplus",)
    usb_vendor_ids = ("2A70",)
    guide_key = "oneplus"
    operations = ("reboot:system", "reboot:recovery", "reboot:bootloader")
    unsupported = (
        UnsupportedOperation(
            "Low-level (MSM) recovery",
            "Qualcomm EDL-based recovery requires OnePlus-signed tools that are not public.",
            "OnePlus service documentation (not public).",
            "OnePlus support or an authorised service centre.",
        ),
    )
    notes = ()


PLUGIN = OnePlusPlugin()
