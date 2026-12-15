"""MediaTek chipset engine: identification and service-mode guidance only."""

from plugins.base.chipset import ChipsetPlugin
from plugins.base.interface import PluginMetadata, UnsupportedOperation


class MediaTekEngine(ChipsetPlugin):
    """MediaTek platforms."""

    metadata = PluginMetadata(
        name="mediatek",
        version="1.0.0",
        kind="chipset",
        chipset="MediaTek",
        description="MediaTek identification and service-mode guidance",
    )
    soc_names = ("mediatek", "mtk")
    platform_pattern = "^mt\\d"
    usb_vendor_ids = ("0E8D",)
    service_modes = {
        "Preloader": (
            "Appears briefly at every power-on with USB connected. Staying there means the device "
            "is waiting for a service tool or cannot continue booting."
        ),
        "BROM": ("Boot ROM download mode used by authorised service tools."),
    }
    unsupported = (
        UnsupportedOperation(
            "Preloader / BROM operations",
            "Low-level MediaTek download protocols require manufacturer authorisation and "
            "device-specific download agents.",
            "The manufacturer's authorised download agent and scatter documentation.",
            "Official recovery mode, system update, or an authorised service centre.",
        ),
    )


PLUGIN = MediaTekEngine()
