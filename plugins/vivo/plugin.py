"""vivo and iQOO devices: manufacturer plugin."""

from plugins.base.interface import PluginMetadata, UnsupportedOperation
from plugins.base.manufacturer import ManufacturerPlugin


class VivoPlugin(ManufacturerPlugin):
    """vivo and iQOO devices."""

    metadata = PluginMetadata(
        name="vivo",
        version="1.0.0",
        kind="manufacturer",
        manufacturer="vivo",
        description="vivo and iQOO devices",
    )
    brands = ("vivo", "iqoo")
    usb_vendor_ids = ("2D95",)
    guide_key = "vivo"
    operations = ("reboot:system", "reboot:recovery")
    unsupported = (
        UnsupportedOperation(
            "Firmware flashing",
            "vivo service firmware tools are restricted to authorised service centres.",
            "vivo service documentation (not public).",
            "System update in Settings or a vivo service centre.",
        ),
    )
    notes = ()


PLUGIN = VivoPlugin()
