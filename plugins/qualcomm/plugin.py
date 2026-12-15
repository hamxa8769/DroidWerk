"""Qualcomm chipset engine: identification and service-mode guidance only."""

from plugins.base.chipset import ChipsetPlugin
from plugins.base.interface import PluginMetadata, UnsupportedOperation


class QualcommEngine(ChipsetPlugin):
    """Qualcomm platforms."""

    metadata = PluginMetadata(
        name="qualcomm",
        version="1.0.0",
        kind="chipset",
        chipset="Qualcomm",
        description="Qualcomm identification and service-mode guidance",
    )
    soc_names = ("qualcomm", "qti", "snapdragon")
    platform_pattern = (
        r"^(msm|sdm|sm\d|apq|kona|lahaina|taro|kalama|pineapple|sun|lito|bengal|holi"
        r"|trinket|atoll|parrot|crow|blair|monaco)"
    )
    usb_vendor_ids = ("05C6",)
    service_modes = {
        "EDL (9008)": (
            "Emergency download mode, entered by the boot ROM when the device cannot boot or by a "
            "deliberate trigger. Flashing in EDL needs a device-specific, manufacturer-signed "
            "programmer."
        ),
    }
    unsupported = (
        UnsupportedOperation(
            "EDL / Firehose operations",
            "Firehose programmers are signed per device by the manufacturer and the protocol use "
            "is restricted to authorised tools.",
            "The manufacturer's signed programmer and service documentation.",
            "Try the brand's recovery key combination; otherwise use an authorised service centre.",
        ),
    )


PLUGIN = QualcommEngine()
