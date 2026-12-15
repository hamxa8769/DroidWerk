"""Unisoc chipset engine: identification and service-mode guidance only."""

from plugins.base.chipset import ChipsetPlugin
from plugins.base.interface import PluginMetadata, UnsupportedOperation


class UnisocEngine(ChipsetPlugin):
    """Unisoc platforms."""

    metadata = PluginMetadata(
        name="unisoc",
        version="1.0.0",
        kind="chipset",
        chipset="Unisoc",
        description="Unisoc identification and service-mode guidance",
    )
    soc_names = ("unisoc", "spreadtrum", "sprd")
    platform_pattern = "^(ums|sp\\d|sc\\d|t\\d{3})"
    usb_vendor_ids = ("1782",)
    service_modes = {
        "Download mode": ("Unisoc USB download mode used by the manufacturer's service tool."),
    }
    unsupported = (
        UnsupportedOperation(
            "Unisoc download operations",
            "The download protocol and firmware packages (PAC) are used with "
            "manufacturer-provided tools only.",
            "The manufacturer's service documentation.",
            "Official recovery mode, system update, or an authorised service centre.",
        ),
    )


PLUGIN = UnisocEngine()
