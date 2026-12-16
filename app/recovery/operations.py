"""Concrete device operations run through the 10-step workflow.

* :class:`RebootOperation`: documented ``adb reboot`` / ``fastboot reboot`` targets. It is
  non-destructive and is verified by waiting for the device to reappear in the expected mode.
* :class:`FactoryImageFlashPlan` and :class:`OtaSideloadPlan`: produce the exact official
  command sequence for Google factory images and OTA sideloading after every check passes.
  **Live execution is disabled** (dry-run only) until these paths have been verified on real
  hardware. Use the official tools listed in the plan instead.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from app.communication.adb_manager import AdbState
from app.core.android_service import AndroidIdentity, AndroidService
from app.core.cancellation import CancelToken
from app.core.operation_manager import (
    DeviceOperation,
    OperationContext,
    Step,
    StepResult,
    StepState,
    wait_for_identity,
)
from app.database.models import VerificationStatus
from app.firmware.compatibility import CompatibilityStatus, check_compatibility
from app.firmware.firmware_parser import PackageFormat, PackageParseError, parse_package

MIN_BATTERY_PERCENT = 50

#: target key -> (title, adb target, fastboot target, expected (source, state))
REBOOT_TARGETS: dict[str, tuple[str, str | None, str | None, tuple[str, str]]] = {
    "system": ("Reboot to system", "", "", ("adb", "device")),
    "recovery": ("Reboot to recovery", "recovery", "recovery", ("adb", "recovery")),
    "bootloader": (
        "Reboot to bootloader (fastboot)",
        "bootloader",
        "bootloader",
        ("fastboot", "fastboot"),
    ),
    "fastbootd": ("Reboot to fastbootd", "fastboot", "fastboot", ("fastboot", "fastbootd")),
}


class RebootOperation(DeviceOperation):
    """Reboot a device into a documented mode and verify it arrives there."""

    def __init__(self, target: str, verify_timeout: float = 120.0) -> None:
        if target not in REBOOT_TARGETS:
            raise ValueError(f"Unknown reboot target {target!r}")
        self.target = target
        self.key = f"reboot:{target}"
        self.title = REBOOT_TARGETS[target][0]
        self.description = (
            "Uses the documented adb/fastboot reboot command. Does not modify user data."
        )
        self._timeout = verify_timeout

    def check_connection(self, identity: AndroidIdentity) -> StepResult:
        """Requires an authorised adb device (normal or recovery) or a fastboot device."""
        _, adb_target, fb_target, _ = REBOOT_TARGETS[self.target]
        if identity.source == "adb" and identity.state in (
            AdbState.DEVICE.value,
            AdbState.RECOVERY.value,
        ):
            ok = adb_target is not None
        elif identity.source == "fastboot":
            ok = fb_target is not None
        else:
            return StepResult(
                Step.VERIFY_CONNECTION,
                StepState.FAILED,
                f"Device is '{identity.state}': {identity.guidance or 'not usable'}",
            )
        if (identity.source, identity.state) == REBOOT_TARGETS[self.target][3]:
            return StepResult(
                Step.VERIFY_CONNECTION, StepState.FAILED, "The device is already in that mode."
            )
        return StepResult(
            Step.VERIFY_CONNECTION,
            StepState.PASSED if ok else StepState.FAILED,
            f"Connected over {identity.source} ({identity.state}).",
        )

    def commands(self, ctx: OperationContext) -> list[str]:
        """The single reboot command."""
        assert ctx.identity is not None
        _, adb_target, fb_target, _ = REBOOT_TARGETS[self.target]
        tool, target = (
            ("adb", adb_target) if ctx.identity.source == "adb" else ("fastboot", fb_target)
        )
        return [f"{tool} -s {ctx.identity.masked_serial} reboot {target or ''}".rstrip()]

    def execute(self, ctx: OperationContext, android: AndroidService) -> str:
        """Send the reboot command."""
        identity = ctx.identity
        assert identity is not None
        _, adb_target, fb_target, _ = REBOOT_TARGETS[self.target]
        if identity.source == "adb":
            if android.adb is None:
                raise RuntimeError("adb is not available")
            android.adb.reboot(identity.serial, adb_target or "")
        else:
            if android.fastboot is None:
                raise RuntimeError("fastboot is not available")
            android.fastboot.reboot(identity.serial, fb_target or "")
        android.forget(identity.serial)
        return f"Reboot command sent ({self.target})."

    def verify(
        self, ctx: OperationContext, android: AndroidService, cancel: CancelToken
    ) -> tuple[bool, str]:
        """Wait until the same serial reappears in the expected mode."""
        identity = ctx.identity
        assert identity is not None
        source, state = REBOOT_TARGETS[self.target][3]
        found = wait_for_identity(
            android,
            lambda i: i.serial == identity.serial and i.source == source and i.state == state,
            cancel,
            timeout=self._timeout,
        )
        if found is None:
            return False, (
                f"The device did not reappear in {state} mode within {self._timeout:.0f} s. "
                "Check the screen. In recovery or bootloader, adb may need the mode's own driver."
            )
        return True, f"Device is now in {state} mode."


class _FirmwarePlan(DeviceOperation):
    """Shared checks for firmware plans (dry-run only)."""

    needs_firmware = True
    live_supported = False
    expected_format: PackageFormat = PackageFormat.GENERIC

    def check_firmware(self, ctx: OperationContext) -> StepResult:
        """Requires a verified package of the expected format."""
        fw = ctx.firmware
        if fw is None:
            return StepResult(
                Step.VALIDATE_FIRMWARE,
                StepState.FAILED,
                "Select a package from the firmware library.",
            )
        if fw.verification_status is not VerificationStatus.VERIFIED:
            return StepResult(
                Step.VALIDATE_FIRMWARE,
                StepState.FAILED,
                f"Package is {fw.verification_status.value}: only verified packages may be used.",
            )
        try:
            meta = parse_package(Path(fw.package_path))
        except (PackageParseError, OSError) as exc:
            return StepResult(
                Step.VALIDATE_FIRMWARE, StepState.FAILED, f"Unreadable package: {exc}"
            )
        if meta.format is not self.expected_format:
            return StepResult(
                Step.VALIDATE_FIRMWARE,
                StepState.FAILED,
                f"Expected a {self.expected_format.value} package, got {meta.format.value}.",
            )
        return StepResult(
            Step.VALIDATE_FIRMWARE,
            StepState.PASSED,
            f"Verified {meta.format.value} package from {fw.source}.",
        )

    def check_compatibility(self, ctx: OperationContext) -> StepResult:
        """Requires a COMPATIBLE verdict and no downgrade."""
        if ctx.firmware is None:
            return StepResult(Step.VALIDATE_COMPATIBILITY, StepState.FAILED, "No package selected.")
        try:
            meta = parse_package(Path(ctx.firmware.package_path))
        except (PackageParseError, OSError) as exc:
            return StepResult(Step.VALIDATE_COMPATIBILITY, StepState.FAILED, str(exc))
        report = check_compatibility(meta, ctx.identity)
        if report.status is not CompatibilityStatus.COMPATIBLE:
            return StepResult(Step.VALIDATE_COMPATIBILITY, StepState.FAILED, report.summary)
        if report.downgrade:
            return StepResult(
                Step.VALIDATE_COMPATIBILITY,
                StepState.FAILED,
                "Downgrades are never performed automatically.",
            )
        return StepResult(Step.VALIDATE_COMPATIBILITY, StepState.PASSED, report.summary)

    def check_prerequisites(self, ctx: OperationContext) -> StepResult:
        """Ownership and backup attestations are required."""
        missing = [k for k in ("owner", "backup") if not ctx.attestations.get(k)]
        if missing:
            return StepResult(
                Step.CHECK_PREREQUISITES, StepState.FAILED, "Confirm ownership and backup first."
            )
        return StepResult(
            Step.CHECK_PREREQUISITES, StepState.PASSED, "Ownership and backup confirmed."
        )

    def execute(self, ctx: OperationContext, android: AndroidService) -> str:  # pragma: no cover
        """Never reached: ``live_supported`` is False, so the manager forces a dry run."""
        raise RuntimeError(self.unsupported_reason)

    def verify(
        self, ctx: OperationContext, android: AndroidService, cancel: CancelToken
    ) -> tuple[bool, str]:  # pragma: no cover
        """Never reached (dry-run only)."""
        return False, self.unsupported_reason


class FactoryImageFlashPlan(_FirmwarePlan):
    """Plan for flashing a Google factory image with the documented flash-all sequence."""

    key = "plan:factory-image"
    title = "Factory image flash plan (dry run)"
    description = "Checks a verified Google factory image and shows the official flash sequence."
    data_loss = "Flashing a factory image with flash-all ERASES ALL USER DATA."
    expected_format = PackageFormat.GOOGLE_FACTORY
    unsupported_reason = (
        "Live flashing is disabled until verified on real hardware. Use Google's Android Flash "
        "Tool (https://flash.android.com) or the package's own flash-all script."
    )

    def check_connection(self, identity: AndroidIdentity) -> StepResult:
        """Requires bootloader (fastboot) mode with an unlocked bootloader."""
        if identity.source != "fastboot" or identity.state != "fastboot":
            return StepResult(
                Step.VERIFY_CONNECTION,
                StepState.FAILED,
                "Reboot the device to the bootloader first.",
            )
        if identity.bootloader_unlocked is not True:
            return StepResult(
                Step.VERIFY_CONNECTION,
                StepState.FAILED,
                "Factory images require an unlocked bootloader. DroidWerk does not "
                "unlock bootloaders; follow the manufacturer's documented process.",
            )
        return StepResult(Step.VERIFY_CONNECTION, StepState.PASSED, "Bootloader mode, unlocked.")

    def commands(self, ctx: OperationContext) -> list[str]:
        """Commands from the package's own flash-all.sh (read, never executed)."""
        if ctx.firmware is None:
            return []
        try:
            with zipfile.ZipFile(ctx.firmware.package_path) as zf:
                script = next(n for n in zf.namelist() if n.endswith("flash-all.sh"))
                text = zf.read(script)[:16_384].decode("utf-8", errors="replace")
        except (OSError, StopIteration, zipfile.BadZipFile):
            return ["(flash-all.sh not readable)"]
        return [line.strip() for line in text.splitlines() if re.match(r"^\s*fastboot\b", line)]


class OtaSideloadPlan(_FirmwarePlan):
    """Plan for applying a full OTA through recovery's 'Apply update from ADB'."""

    key = "plan:ota-sideload"
    title = "OTA sideload plan (dry run)"
    description = "Checks a verified OTA package and shows the documented sideload steps."
    data_loss = (
        "A full OTA normally keeps user data, but back up first: failures can require a reset."
    )
    expected_format = PackageFormat.ANDROID_OTA
    unsupported_reason = (
        "Live sideloading is disabled until verified on real hardware. Follow "
        "https://developers.google.com/android/ota for Pixel devices or the manufacturer's guide."
    )

    def check_connection(self, identity: AndroidIdentity) -> StepResult:
        """Requires recovery (sideload) or an authorised adb device to reboot first."""
        if identity.source == "adb" and identity.state in ("sideload", "recovery", "device"):
            return StepResult(
                Step.VERIFY_CONNECTION, StepState.PASSED, f"Connected over adb ({identity.state})."
            )
        return StepResult(
            Step.VERIFY_CONNECTION,
            StepState.FAILED,
            "Connect the device with USB debugging authorised.",
        )

    def commands(self, ctx: OperationContext) -> list[str]:
        """The documented sideload sequence."""
        name = Path(ctx.firmware.package_path).name if ctx.firmware else "<ota.zip>"
        return [
            "adb reboot recovery",
            "(on the device) Apply update from ADB",
            f"adb sideload {name}",
        ]
