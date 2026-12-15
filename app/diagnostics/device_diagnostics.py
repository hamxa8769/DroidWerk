"""Connection and driver diagnostics from USB, ADB and Fastboot observations."""

from __future__ import annotations

from app.communication.platform_tools import PLATFORM_TOOLS_URL, PlatformTools
from app.communication.usb_manager import CM_PROB_FAILED_INSTALL, UsbScanResult
from app.communication.usb_vendors import ModeHint
from app.core.android_service import AndroidPollResult
from app.diagnostics import Category, Finding, Severity

#: Windows "device reported a problem and was stopped" / descriptor failures.
CM_PROB_FAILED_POST_START = 43


def diagnose_connection(
    scan: UsbScanResult, android: AndroidPollResult | None, tools: PlatformTools
) -> list[Finding]:
    """Findings about cables, drivers, authorisation and platform-tools."""
    findings: list[Finding] = []

    if not scan.success:
        findings.append(
            Finding(
                "usb.scan_failed",
                "USB discovery failed",
                Severity.WARNING,
                Category.CONFIGURATION,
                scan.error or "Unknown error",
                "Restart DroidWerk. If it persists, check that PowerShell is available.",
            )
        )

    if not tools.available:
        findings.append(
            Finding(
                "tools.missing",
                "ADB/Fastboot not installed",
                Severity.WARNING,
                Category.CONFIGURATION,
                "Confirmed identification and diagnostics need Google's SDK Platform-Tools.",
                f"Install Platform-Tools from {PLATFORM_TOOLS_URL} and set the folder in Settings.",
            )
        )

    for device in scan.devices:
        code = device.worst_problem_code
        if code == CM_PROB_FAILED_INSTALL and device.is_android_candidate:
            findings.append(
                Finding(
                    "usb.driver_missing",
                    f"Driver missing for {device.name}",
                    Severity.WARNING,
                    Category.CONFIGURATION,
                    "Windows has no driver for this Android interface (code 28).",
                    "Install the manufacturer's official USB driver (or Google USB Driver for "
                    "Pixel).",
                )
            )
        elif code == CM_PROB_FAILED_POST_START:
            findings.append(
                Finding(
                    "usb.descriptor_failed",
                    f"USB device failed: {device.name}",
                    Severity.WARNING,
                    Category.HARDWARE,
                    "Windows reports that the device stopped responding (code 43). Common causes "
                    "are a charge-only or damaged cable, a loose port, or a faulty phone USB port.",
                    "Try a known-good data cable and another USB port (directly on the PC, not a "
                    "hub). "
                    "If it persists with several cables, the phone's port may need service.",
                )
            )
        if device.mode_hint in (ModeHint.MTK_PRELOADER, ModeHint.QUALCOMM_EDL):
            mode = (
                "MediaTek preloader"
                if device.mode_hint is ModeHint.MTK_PRELOADER
                else ("Qualcomm emergency download (EDL)")
            )
            findings.append(
                Finding(
                    "usb.low_level_mode",
                    f"Device in {mode} mode",
                    Severity.WARNING,
                    Category.SOFTWARE,
                    f"{device.name} is in a low-level {mode} mode. A briefly appearing preloader "
                    "port "
                    "during power-on is normal; staying in this mode usually means the device "
                    "cannot "
                    "boot normally.",
                    "DroidWerk does not use low-level chipset modes. Try the manufacturer's "
                    "recovery "
                    "key combination; otherwise use the manufacturer's official service.",
                )
            )

    if android is not None:
        for identity in android.identities:
            if identity.source == "adb" and identity.guidance:
                findings.append(
                    Finding(
                        f"adb.{identity.state.replace(' ', '_')}",
                        f"ADB device {identity.state}",
                        Severity.WARNING,
                        Category.CONNECTION,
                        identity.guidance,
                        identity.guidance,
                    )
                )
        for error in android.errors:
            findings.append(
                Finding(
                    "tools.error",
                    "Platform-tools error",
                    Severity.WARNING,
                    Category.CONFIGURATION,
                    error,
                    "Reconnect the device. If it persists, restart the adb server or the PC.",
                )
            )
        confirmed = {i.serial for i in android.identities}
        hidden = [
            d
            for d in scan.android_devices
            if d.serial
            and d.serial not in confirmed
            and d.worst_problem_code == 0
            and d.mode_hint not in (ModeHint.MTK_PRELOADER, ModeHint.QUALCOMM_EDL)
        ]
        for device in hidden:
            findings.append(
                Finding(
                    "adb.not_visible",
                    f"{device.name} is not visible to ADB",
                    Severity.INFO,
                    Category.CONFIGURATION,
                    "Windows sees the phone on USB, but ADB does not (USB debugging off or not "
                    "authorised, or MTP/charge-only mode).",
                    "Enable Developer options → USB debugging, then accept the authorisation "
                    "prompt.",
                )
            )

    if not scan.android_devices and not (android and android.identities):
        findings.append(
            Finding(
                "usb.no_device",
                "No Android device connected",
                Severity.INFO,
                Category.CONNECTION,
                "No Android-related USB device is attached.",
                "Connect the phone with a data-capable cable and unlock the screen.",
            )
        )
    return findings
