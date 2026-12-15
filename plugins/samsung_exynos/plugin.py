"""Samsung Exynos chipset engine: identification and service-mode guidance only."""

from plugins.base.chipset import ChipsetPlugin
from plugins.base.interface import PluginMetadata, UnsupportedOperation


class ExynosEngine(ChipsetPlugin):
    """Samsung Exynos platforms."""

    metadata = PluginMetadata(
        name="samsung_exynos",
        version="1.0.0",
        kind="chipset",
        chipset="Samsung Exynos",
        description="Samsung Exynos identification and service-mode guidance",
    )
    soc_names = ("samsung", "exynos")
    platform_pattern = "^(exynos|universal|s5e|erd)"
    usb_vendor_ids = ()
    service_modes = {
        "Download mode": (
            "Samsung's firmware download mode (Odin protocol), used with Samsung's official tools."
        ),
    }
    unsupported = (
        UnsupportedOperation(
            "Download-mode flashing",
            "The download-mode protocol is proprietary and not publicly documented.",
            "Samsung's official service documentation (not public).",
            "Samsung Smart Switch or an authorised Samsung service centre.",
        ),
    )


PLUGIN = ExynosEngine()
