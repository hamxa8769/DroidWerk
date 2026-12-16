"""Identity building, caching and history recording for ADB/Fastboot devices."""

from __future__ import annotations

import subprocess
from pathlib import Path

from app.communication.adb_manager import AdbDevice, AdbManager, AdbState
from app.communication.connection_monitor import ConnectionMonitor
from app.communication.fastboot_manager import FastbootDevice, FastbootManager
from app.communication.platform_tools import PlatformTools, ToolInfo
from app.communication.usb_manager import MockUsbBackend, UsbManager
from app.core.android_service import (
    AndroidService,
    chipset_from_props,
    identity_from_adb,
    identity_from_fastboot,
)
from app.core.application import build_context
from app.core.demo import DEMO_SERIAL, demo_context_kwargs
from app.core.device_manager import DeviceManager
from app.database.repositories import DeviceRepository

ADB = Path("adb.exe")
FASTBOOT = Path("fastboot.exe")
PROPS = (
    "[ro.product.manufacturer]: [Google]\n[ro.product.model]: [Pixel 7]\n"
    "[ro.product.device]: [panther]\n[ro.build.version.release]: [15]\n"
    "[ro.build.version.sdk]: [35]\n[ro.build.version.security_patch]: [2026-10-05]\n"
    "[ro.soc.manufacturer]: [Google]\n[ro.soc.model]: [GS201]\n"
)


def _devices(*lines: str) -> tuple[int, str, str]:
    return (0, "List of devices attached\n" + "\n".join(lines) + "\n", "")


# ---------------------------------------------------------------- identity building
def test_identity_from_adb_uses_device_values_only() -> None:
    device = AdbDevice("SER1", AdbState.DEVICE, {"model": "Pixel_7"})
    props = {
        "ro.product.manufacturer": "Google",
        "ro.product.model": "Pixel 7",
        "ro.build.version.release": "15",
    }
    identity = identity_from_adb(device, props)
    assert identity.display_name == "Google Pixel 7"
    assert identity.android_version == "15"
    assert identity.security_patch is None  # not reported -> not invented
    assert identity.connection_mode == "adb"


def test_display_name_avoids_duplicate_brand() -> None:
    identity = identity_from_adb(
        AdbDevice("S", AdbState.DEVICE),
        {"ro.product.manufacturer": "Xiaomi", "ro.product.model": "Xiaomi 13T"},
    )
    assert identity.display_name == "Xiaomi 13T"


def test_unauthorized_identity_has_guidance_and_no_facts() -> None:
    identity = identity_from_adb(AdbDevice("S", AdbState.UNAUTHORIZED), {})
    assert identity.model is None
    assert "Allow USB debugging" in identity.guidance
    assert identity.connection_mode == "adb:unauthorized"
    assert identity.display_name == "Android device (unauthorized)"


def test_chipset_prefers_soc_props() -> None:
    assert (
        chipset_from_props(
            {
                "ro.soc.manufacturer": "Qualcomm",
                "ro.soc.model": "SM8550",
                "ro.board.platform": "kalama",
            }
        )
        == "Qualcomm SM8550"
    )
    assert chipset_from_props({"ro.board.platform": "mt6765"}) == "platform mt6765"
    assert chipset_from_props({}) is None


def test_identity_from_fastboot() -> None:
    identity = identity_from_fastboot(
        FastbootDevice("S", "fastboot"),
        {"product": "beyond1", "unlocked": "yes", "version-bootloader": "BL1"},
    )
    assert identity.bootloader_unlocked is True
    assert identity.android_version is None
    assert identity.display_name == "Device in fastboot mode"
    assert identity.connection_mode == "fastboot"


# ---------------------------------------------------------------- service polling
def test_properties_are_read_once_per_connection(fake_runner) -> None:  # type: ignore[no-untyped-def]
    runner = fake_runner(
        {
            ("adb", "devices", "-l"): _devices("SER1  device usb:1 model:Pixel_7"),
            ("adb", "-s", "SER1", "shell", "getprop"): (0, PROPS, ""),
        }
    )
    service = AndroidService(AdbManager(ADB, runner=runner), None)
    first = service.poll()
    second = service.poll()
    assert first.identities[0].model == "Pixel 7"
    assert first.identities[0].chipset == "Google GS201"
    assert len(first.arrived) == 1 and second.arrived == ()
    assert runner.calls.count(("adb", "-s", "SER1", "shell", "getprop")) == 1


def test_authorisation_change_triggers_new_read(fake_runner) -> None:  # type: ignore[no-untyped-def]
    runner = fake_runner(
        {
            ("adb", "devices", "-l"): _devices("SER1  unauthorized usb:1"),
            ("adb", "-s", "SER1", "shell", "getprop"): (0, PROPS, ""),
        }
    )
    service = AndroidService(AdbManager(ADB, runner=runner), None)
    assert service.poll().identities[0].model is None
    runner.responses[("adb", "devices", "-l")] = _devices("SER1  device usb:1")
    result = service.poll()
    assert result.identities[0].model == "Pixel 7"
    assert len(result.arrived) == 1


def test_failed_property_read_is_retried(fake_runner) -> None:  # type: ignore[no-untyped-def]
    key = ("adb", "-s", "SER1", "shell", "getprop")
    runner = fake_runner(
        {("adb", "devices", "-l"): _devices("SER1  device"), key: (1, "", "error: closed")}
    )
    service = AndroidService(AdbManager(ADB, runner=runner), None)
    assert "Could not read properties" in (service.poll().identities[0].error or "")
    runner.responses[key] = (0, PROPS, "")
    assert service.poll().identities[0].model == "Pixel 7"


def test_listing_failure_keeps_known_devices(fake_runner) -> None:  # type: ignore[no-untyped-def]
    runner = fake_runner(
        {
            ("adb", "devices", "-l"): _devices("SER1  device"),
            ("adb", "-s", "SER1", "shell", "getprop"): (0, PROPS, ""),
        }
    )
    service = AndroidService(AdbManager(ADB, runner=runner), None)
    service.poll()
    runner.responses[("adb", "devices", "-l")] = subprocess.TimeoutExpired("adb", 10)
    result = service.poll()
    assert result.errors and "did not respond" in result.errors[0]
    assert [i.model for i in result.identities] == ["Pixel 7"]


def test_removed_device_disappears(fake_runner) -> None:  # type: ignore[no-untyped-def]
    runner = fake_runner(
        {
            ("adb", "devices", "-l"): _devices("SER1  device"),
            ("adb", "-s", "SER1", "shell", "getprop"): (0, PROPS, ""),
        }
    )
    service = AndroidService(AdbManager(ADB, runner=runner), None)
    service.poll()
    runner.responses[("adb", "devices", "-l")] = _devices()
    assert service.poll().identities == ()


def test_fastboot_polling(fake_runner) -> None:  # type: ignore[no-untyped-def]
    runner = fake_runner(
        {
            ("fastboot", "devices"): (0, "FB1\tfastboot\n", ""),
            ("fastboot", "-s", "FB1", "getvar", "all"): (0, "", "(bootloader) product: panther\n"),
        }
    )
    result = AndroidService(None, FastbootManager(FASTBOOT, runner=runner)).poll()
    assert result.identities[0].codename == "panther"
    assert not result.adb_available and result.fastboot_available


def test_from_tools_builds_only_available_managers() -> None:
    service = AndroidService.from_tools(PlatformTools(adb=ToolInfo("adb", ADB, "35")))
    assert service.adb_available and not service.fastboot_available


# ---------------------------------------------------------------- device manager
def test_confirmed_identity_recorded_instead_of_usb_hint(db, fake_runner, device_factory) -> None:  # type: ignore[no-untyped-def]
    usb = device_factory(instance="SER1")  # Samsung VID, serial matches adb
    runner = fake_runner(
        {
            ("adb", "devices", "-l"): _devices("SER1  device"),
            ("adb", "-s", "SER1", "shell", "getprop"): (0, PROPS, ""),
        }
    )
    repo = DeviceRepository(db)
    manager = DeviceManager(
        ConnectionMonitor(UsbManager(MockUsbBackend([usb]))),
        repo,
        AndroidService(AdbManager(ADB, runner=runner), None),
    )
    outcome = manager.refresh()
    assert outcome.recorded == 1
    (record,) = repo.recent()
    assert record.model == "Pixel 7" and record.android_version == "15"
    assert record.connection_mode == "adb"
    assert outcome.identity_for(usb) is not None
    assert manager.refresh().recorded == 0


def test_unauthorized_device_is_not_recorded_as_confirmed(db, fake_runner, device_factory) -> None:  # type: ignore[no-untyped-def]
    usb = device_factory(instance="SER1")
    runner = fake_runner({("adb", "devices", "-l"): _devices("SER1  unauthorized")})
    repo = DeviceRepository(db)
    manager = DeviceManager(
        ConnectionMonitor(UsbManager(MockUsbBackend([usb]))),
        repo,
        AndroidService(AdbManager(ADB, runner=runner), None),
    )
    assert manager.refresh().recorded == 0  # serial matched: no duplicate USB hint row
    assert repo.count() == 0


def test_demo_context_end_to_end(tmp_path) -> None:  # type: ignore[no-untyped-def]
    ctx = build_context(
        tmp_path, database_path=":memory:", console_logging=False, **demo_context_kwargs()
    )
    outcome = ctx.device_manager.refresh()
    by_state = {i.state: i for i in outcome.identities}
    assert by_state["device"].model == "Demo Phone X1"
    assert by_state["device"].serial == DEMO_SERIAL
    assert "unauthorized" in by_state and "fastboot" in by_state
    assert ctx.tools.adb is not None
    models = {r.model for r in ctx.devices.recent()}
    assert {"Demo Phone X1", "demo_tablet"} <= models
    ctx.shutdown()
