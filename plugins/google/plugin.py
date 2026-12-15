"""Google Pixel devices: manufacturer plugin."""

from plugins.base.interface import PluginMetadata
from plugins.base.manufacturer import ManufacturerPlugin


class GooglePlugin(ManufacturerPlugin):
    """Google Pixel devices."""

    metadata = PluginMetadata(
        name="google",
        version="1.0.0",
        kind="manufacturer",
        manufacturer="Google",
        description="Google Pixel devices",
    )
    brands = ("google",)
    usb_vendor_ids = ("18D1",)
    guide_key = "google"
    operations = (
        "reboot:system",
        "reboot:recovery",
        "reboot:bootloader",
        "reboot:fastbootd",
        "plan:factory-image",
        "plan:ota-sideload",
    )
    unsupported = ()
    notes = (
        "Factory images and full OTAs are published by Google with SHA-256 checksums.",
        "Bootloader unlocking (needed for factory images) is not performed by DroidWerk; follow "
        "Google's documented process.",
    )


PLUGIN = GooglePlugin()
