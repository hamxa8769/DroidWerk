"""Samsung Galaxy devices: manufacturer plugin."""

from plugins.base.interface import PluginMetadata, UnsupportedOperation
from plugins.base.manufacturer import ManufacturerPlugin


class SamsungPlugin(ManufacturerPlugin):
    """Samsung Galaxy devices."""

    metadata = PluginMetadata(
        name="samsung",
        version="1.0.0",
        kind="manufacturer",
        manufacturer="Samsung",
        description="Samsung Galaxy devices",
    )
    brands = ("samsung",)
    usb_vendor_ids = ("04E8",)
    guide_key = "samsung"
    operations = ("reboot:system", "reboot:recovery")
    unsupported = (
        UnsupportedOperation(
            "Firmware flashing (Odin / download mode)",
            "Samsung devices have no fastboot; firmware is installed in download mode with "
            "Samsung's proprietary protocol, which is not publicly documented.",
            "Samsung's official service documentation for the download-mode protocol (not public).",
            "Samsung Smart Switch emergency recovery or an authorised Samsung service centre.",
        ),
        UnsupportedOperation(
            "Reboot to bootloader / fastbootd",
            "On Samsung, 'adb reboot bootloader' enters download mode, not fastboot, so the "
            "result cannot be verified with fastboot.",
            "Not applicable.",
            "Use recovery mode or Smart Switch.",
        ),
    )
    notes = (
        "Odin packages can be stored and integrity-checked in the firmware library (embedded MD5).",
    )


PLUGIN = SamsungPlugin()
