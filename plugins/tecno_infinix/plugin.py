"""Tecno, Infinix and itel (Transsion) devices: manufacturer plugin."""

from plugins.base.interface import PluginMetadata, UnsupportedOperation
from plugins.base.manufacturer import ManufacturerPlugin


class TecnoInfinixPlugin(ManufacturerPlugin):
    """Tecno, Infinix and itel (Transsion) devices."""

    metadata = PluginMetadata(
        name="tecno_infinix",
        version="1.0.0",
        kind="manufacturer",
        manufacturer="Tecno / Infinix",
        description="Tecno, Infinix and itel (Transsion) devices",
    )
    brands = ("tecno", "infinix", "itel")
    usb_vendor_ids = ()
    guide_key = "tecno_infinix"
    operations = ("reboot:system", "reboot:recovery")
    unsupported = (
        UnsupportedOperation(
            "Firmware flashing",
            "These devices use MediaTek or Unisoc service tools that require manufacturer "
            "authorisation.",
            "Transsion service documentation (not public).",
            "System update in Settings or Carlcare service.",
        ),
    )
    notes = (
        "USB vendor ID is usually MediaTek's or Unisoc's, so detection relies on the brand "
        "reported over ADB.",
    )


PLUGIN = TecnoInfinixPlugin()
