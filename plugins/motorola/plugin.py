"""Motorola devices: manufacturer plugin."""

from plugins.base.interface import PluginMetadata, UnsupportedOperation
from plugins.base.manufacturer import ManufacturerPlugin


class MotorolaPlugin(ManufacturerPlugin):
    """Motorola devices."""

    metadata = PluginMetadata(
        name="motorola",
        version="1.0.0",
        kind="manufacturer",
        manufacturer="Motorola",
        description="Motorola devices",
    )
    brands = ("motorola", "lenovo")
    usb_vendor_ids = ("22B8",)
    guide_key = "motorola"
    operations = ("reboot:system", "reboot:recovery", "reboot:bootloader")
    unsupported = (
        UnsupportedOperation(
            "Firmware flashing",
            "Motorola firmware packages are distributed for use with Motorola's own repair tool.",
            "Motorola service documentation.",
            "Motorola's official PC repair tool or service centre.",
        ),
    )
    notes = ()


PLUGIN = MotorolaPlugin()
