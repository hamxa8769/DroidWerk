"""Clearly-labelled simulated hardware for ``--demo`` mode, screenshots and UI work.

Every simulated device, model and tool is named "Demo …", so demo data can never be mistaken
for a real detection. The fake adb/fastboot runner returns realistic output, so demo mode
exercises the same parsers and services as real hardware.
"""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.communication.ios_manager import AppleService
from app.communication.platform_tools import PlatformTools, PlatformToolsLocator, ToolInfo
from app.communication.usb_manager import MockUsbBackend, UsbDevice, UsbInterface

DEMO_SERIAL = "DEMO0000SERIAL01"
DEMO_UDID = "deadbeef00000000000000000000000000000001"

_ADB_DEVICES = (
    "List of devices attached\n"
    f"{DEMO_SERIAL}       device usb:1-4 product:demo_x1 model:Demo_Phone_X1 device:demox1 "
    "transport_id:1\n"
    "DEMO0000SERIAL02       unauthorized usb:1-6 transport_id:2\n"
)

_GETPROP = "\n".join(
    f"[{k}]: [{v}]"
    for k, v in {
        "ro.product.manufacturer": "Demo",
        "ro.product.brand": "demo",
        "ro.product.model": "Demo Phone X1",
        "ro.product.device": "demox1",
        "ro.build.version.release": "14",
        "ro.build.version.sdk": "34",
        "ro.build.version.security_patch": "2026-11-05",
        "ro.build.id": "DEMO.261105.001",
        "ro.build.display.id": "DEMO.261105.001 release-keys",
        "ro.soc.manufacturer": "Demo",
        "ro.soc.model": "DS9000",
        "ro.build.date.utc": "1793836800",
        "sys.boot_completed": "1",
        "ro.boot.verifiedbootstate": "green",
        "ro.boot.flash.locked": "1",
        "gsm.version.baseband": "DEMO-MODEM-1.0",
        "ro.serialno": DEMO_SERIAL,  # present on real devices; dropped by the allow-list
    }.items()
)

_IDEVICE_INFO = "\n".join(
    f"{k}: {v}"
    for k, v in {
        "DeviceName": "Demo iPhone",
        "ProductType": "iPhone15,2",
        "ProductVersion": "17.4",
        "BuildVersion": "21E219",
        "ModelNumber": "MQ0D3",
        "HardwareModel": "D73AP",
        "CPUArchitecture": "arm64e",
        "DeviceClass": "iPhone",
        "SerialNumber": "DEMOIOSSERIAL1",  # present on real devices; dropped by the allow-list
    }.items()
)
_IDEVICE_BATTERY = "BatteryCurrentCapacity: 82\nBatteryIsCharging: false\n"
_IDEVICE_DISK = "TotalDiskCapacity: 128000000000\nTotalDataAvailable: 52000000000\n"

_FASTBOOT_DEVICES = "DEMOFB000001\tfastboot\n"
_GETVAR = (
    "(bootloader) product: demo_tablet\n"
    "(bootloader) version-bootloader: DEMO-BL-1.2\n"
    "(bootloader) unlocked: no\n"
    "(bootloader) current-slot: a\n"
    "(bootloader) serialno: DEMOFB000001\n"
    "all: Done!!\n"
)


def demo_usb_backend() -> MockUsbBackend:
    """USB bus with one phone, one MediaTek device lacking a driver and one non-Android device."""
    return MockUsbBackend(
        [
            UsbDevice(
                instance_id=f"USB\\VID_04E8&PID_6860\\{DEMO_SERIAL}",
                vendor_id="04E8",
                product_id="6860",
                name="Demo Samsung Composite Device",
                manufacturer="Demo (simulated)",
                status="OK",
                interfaces=(UsbInterface("Demo ADB Interface"), UsbInterface("Demo MTP")),
                serial=DEMO_SERIAL,
            ),
            UsbDevice(
                instance_id="USB\\VID_0E8D&PID_2000\\5&DEMO&0&2",
                vendor_id="0E8D",
                product_id="2000",
                name="Demo MediaTek PreLoader USB VCOM",
                manufacturer="Demo (simulated)",
                status="Error",
                problem_code=28,
            ),
            UsbDevice(
                instance_id="USB\\VID_046D&PID_C52B\\6&DEMO&0&1",
                vendor_id="046D",
                product_id="C52B",
                name="Demo USB Receiver",
                status="OK",
            ),
            UsbDevice(
                instance_id=f"USB\\VID_05AC&PID_12A8\\{DEMO_UDID}",
                vendor_id="05AC",
                product_id="12A8",
                name="Demo Apple iPhone",
                manufacturer="Demo (simulated)",
                status="OK",
                interfaces=(UsbInterface("Demo Apple Mobile Device USB"),),
            ),
        ]
    )


def demo_runner(args: Sequence[str], timeout: float) -> subprocess.CompletedProcess[str]:
    """Fake process runner answering the read-only adb/fastboot commands DroidWerk uses."""
    del timeout
    tool = Path(args[0]).stem
    rest = list(args[1:])
    stdout, stderr = "", ""
    if tool == "adb" and rest == ["devices", "-l"]:
        stdout = _ADB_DEVICES
    elif tool == "adb" and rest[-2:] == ["shell", "getprop"]:
        stdout = _GETPROP
    elif tool == "fastboot" and rest == ["devices"]:
        stdout = _FASTBOOT_DEVICES
    elif tool == "fastboot" and rest[-2:] == ["getvar", "all"]:
        stderr = _GETVAR
    elif tool == "idevice_id" and rest == ["-l"]:
        stdout = DEMO_UDID + "\n"
    elif tool == "ideviceinfo" and rest[-2:] == ["-q", "com.apple.mobile.battery"]:
        stdout = _IDEVICE_BATTERY
    elif tool == "ideviceinfo" and rest[-2:] == ["-q", "com.apple.disk_usage"]:
        stdout = _IDEVICE_DISK
    elif tool == "ideviceinfo" and rest[:2] == ["-u", DEMO_UDID]:
        stdout = _IDEVICE_INFO
    else:
        return subprocess.CompletedProcess(list(args), 1, "", "unsupported in demo")
    return subprocess.CompletedProcess(list(args), 0, stdout, stderr)


def demo_apple_service() -> AppleService:
    """An :class:`AppleService` wired to the demo runner (no real iOS tools needed)."""
    tools = {"idevice_id": Path("demo/idevice_id"), "ideviceinfo": Path("demo/ideviceinfo")}
    return AppleService(tools, runner=demo_runner)


class DemoToolsLocator(PlatformToolsLocator):
    """Reports demo adb/fastboot binaries without touching the filesystem."""

    def __init__(self) -> None:
        super().__init__(Path("."), runner=demo_runner, env={}, which=lambda _name: None)

    def locate(self, configured: str = "") -> PlatformTools:
        """Return fixed demo tools."""
        del configured
        return PlatformTools(
            adb=ToolInfo("adb", Path("demo/adb"), "35.0.2-demo"),
            fastboot=ToolInfo("fastboot", Path("demo/fastboot"), "35.0.2-demo"),
        )


def demo_context_kwargs() -> dict[str, Any]:
    """Keyword arguments for ``build_context`` that switch every hardware source to demo."""
    return {
        "usb_backend": demo_usb_backend(),
        "tools_locator": DemoToolsLocator(),
        "tool_runner": demo_runner,
        "apple_service": demo_apple_service(),
    }


def write_demo_ota(path: Path) -> Path:
    """Create a tiny, clearly-labelled demo OTA package (metadata only, no images)."""
    import zipfile

    metadata = (
        "ota-type=AB\n"
        "post-build=demo/demo_x1/demox1:15/DEMO.261205.001/1:user/release-keys\n"
        "post-timestamp=1796428800\n"
        "post-security-patch-level=2026-12-05\n"
        "pre-device=demox1\n"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("META-INF/com/android/metadata", metadata)
        zf.writestr("DEMO-README.txt", "Simulated package for DroidWerk demo mode. Not firmware.")
    return path
