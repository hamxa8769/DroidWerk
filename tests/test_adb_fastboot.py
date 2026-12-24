"""ADB and Fastboot parsing and read-only managers."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.communication.adb_manager import (
    AdbManager,
    AdbState,
    parse_battery,
    parse_devices,
    parse_getprop,
)
from app.communication.fastboot_manager import FastbootManager, parse_getvar
from app.communication.fastboot_manager import parse_devices as parse_fastboot_devices
from app.communication.platform_tools import PlatformToolError
from app.core.logging_config import SensitiveValueRegistry

ADB = Path("C:/pt/adb.exe")
FASTBOOT = Path("C:/pt/fastboot.exe")

DEVICES_OUTPUT = """\
* daemon not running; starting now at tcp:5037
* daemon started successfully
List of devices attached
R58M123ABCD            device usb:1-4 product:beyond1lteeea model:SM_G973F device:beyond1 transport_id:3
0123456789ABCDEF       unauthorized usb:1-6 transport_id:4
emulator-5554          offline transport_id:1
192.168.1.20:5555      device product:panther model:Pixel_7 device:panther transport_id:5
ZY22ABCDEF             recovery usb:1-2 transport_id:6
ABCD1234               no permissions (missing udev rules? user is in the plugdev group); see [http://developer.android.com/tools/device.html] usb:1-3
"""

GETPROP_OUTPUT = """\
[ro.product.manufacturer]: [samsung]
[ro.product.model]: [SM-G973F]
[ro.product.device]: [beyond1]
[ro.build.version.release]: [12]
[ro.build.version.sdk]: [31]
[ro.build.version.security_patch]: [2024-01-01]
[ro.board.platform]: [exynos5]
[ro.serialno]: [R58M123ABCD]
[ro.boot.serialno]: [R58M123ABCD]
[persist.sys.timezone]: [Asia/Karachi]
[ro.build.id]: []
garbage line
"""

GETVAR_OUTPUT = """\
(bootloader) version-bootloader: G973FXXU9FVL1
(bootloader) product: beyond1
(bootloader) serialno: R58M123ABCD
(bootloader) partition-size:system: 0x1000
(bootloader) unlocked: no
(bootloader) current-slot: a
all: Done!!
Finished. Total time: 0.012s
"""


# ---------------------------------------------------------------- adb parsing
def test_parse_adb_devices_states_and_attributes() -> None:
    devices = {d.serial: d for d in parse_devices(DEVICES_OUTPUT)}
    assert set(devices) == {
        "R58M123ABCD",
        "0123456789ABCDEF",
        "emulator-5554",
        "192.168.1.20:5555",
        "ZY22ABCDEF",
        "ABCD1234",
    }
    phone = devices["R58M123ABCD"]
    assert phone.state is AdbState.DEVICE
    assert phone.attributes["model"] == "SM_G973F"
    assert phone.transport == "usb"
    assert devices["0123456789ABCDEF"].state is AdbState.UNAUTHORIZED
    assert devices["emulator-5554"].state is AdbState.OFFLINE
    assert devices["192.168.1.20:5555"].transport == "network"
    assert devices["ZY22ABCDEF"].state is AdbState.RECOVERY
    assert devices["ABCD1234"].state is AdbState.NO_PERMISSIONS


def test_parse_adb_devices_empty() -> None:
    assert parse_devices("List of devices attached\n\n") == []


def test_states_that_can_read_properties() -> None:
    assert AdbState.DEVICE.can_read_properties and AdbState.RECOVERY.can_read_properties
    assert not AdbState.UNAUTHORIZED.can_read_properties
    assert "Allow USB debugging" in AdbState.UNAUTHORIZED.guidance


def test_getprop_keeps_only_allow_listed_non_empty_values() -> None:
    props = parse_getprop(GETPROP_OUTPUT)
    assert props["ro.product.model"] == "SM-G973F"
    assert props["ro.build.version.release"] == "12"
    assert "ro.serialno" not in props and "ro.boot.serialno" not in props
    assert "persist.sys.timezone" not in props
    assert "ro.build.id" not in props  # empty value


# ---------------------------------------------------------------- adb manager
def test_adb_list_devices_registers_serials(fake_runner) -> None:  # type: ignore[no-untyped-def]
    registry = SensitiveValueRegistry()
    runner = fake_runner({("adb", "devices", "-l"): (0, DEVICES_OUTPUT, "")})
    devices = AdbManager(ADB, runner=runner, registry=registry).list_devices()
    assert len(devices) == 6
    assert "R58M123ABCD" not in registry.redact("serial R58M123ABCD")


def test_adb_get_properties_uses_serial_argument(fake_runner) -> None:  # type: ignore[no-untyped-def]
    runner = fake_runner(
        {("adb", "-s", "R58M123ABCD", "shell", "getprop"): (0, GETPROP_OUTPUT, "")}
    )
    props = AdbManager(ADB, runner=runner).get_properties("R58M123ABCD")
    assert props["ro.product.manufacturer"] == "samsung"
    assert runner.calls == [("adb", "-s", "R58M123ABCD", "shell", "getprop")]


def test_adb_refuses_suspicious_serial(fake_runner) -> None:  # type: ignore[no-untyped-def]
    runner = fake_runner({})
    with pytest.raises(PlatformToolError):
        AdbManager(ADB, runner=runner).get_properties("x; reboot")
    assert runner.calls == []  # nothing was executed


@pytest.mark.parametrize(
    ("response", "message"),
    [
        ((1, "", "error: protocol fault"), "protocol fault"),
        (subprocess.TimeoutExpired("adb", 10), "did not respond"),
        (FileNotFoundError(), "missing"),
        (PermissionError("denied"), "could not start"),
    ],
)
def test_adb_list_failures(fake_runner, response, message: str) -> None:  # type: ignore[no-untyped-def]
    runner = fake_runner({("adb", "devices", "-l"): response})
    with pytest.raises(PlatformToolError, match=message):
        AdbManager(ADB, runner=runner).list_devices()


def test_adb_getprop_failures(fake_runner) -> None:  # type: ignore[no-untyped-def]
    key = ("adb", "-s", "SER1234", "shell", "getprop")
    with pytest.raises(PlatformToolError, match="device unauthorized"):
        AdbManager(
            ADB, runner=fake_runner({key: (1, "", "error: device unauthorized.")})
        ).get_properties("SER1234")
    with pytest.raises(PlatformToolError, match="no identity properties"):
        AdbManager(ADB, runner=fake_runner({key: (0, "[a]: [b]\n", "")})).get_properties("SER1234")


# ---------------------------------------------------------------- fastboot
def test_parse_fastboot_devices() -> None:
    output = "R58M123ABCD\tfastboot\nPIXEL7SER\tfastbootd\n\nwaiting for any device\n"
    devices = parse_fastboot_devices(output)
    assert [(d.serial, d.mode) for d in devices] == [
        ("R58M123ABCD", "fastboot"),
        ("PIXEL7SER", "fastbootd"),
    ]


def test_parse_getvar_allow_list() -> None:
    values = parse_getvar(GETVAR_OUTPUT)
    assert values == {
        "version-bootloader": "G973FXXU9FVL1",
        "product": "beyond1",
        "unlocked": "no",
        "current-slot": "a",
    }


def test_fastboot_getvar_reads_stderr_and_tolerates_nonzero_exit(fake_runner) -> None:  # type: ignore[no-untyped-def]
    runner = fake_runner(
        {("fastboot", "-s", "R58M123ABCD", "getvar", "all"): (1, "", GETVAR_OUTPUT)}
    )
    values = FastbootManager(FASTBOOT, runner=runner).get_variables("R58M123ABCD")
    assert values["product"] == "beyond1"


def test_fastboot_getvar_without_values_fails(fake_runner) -> None:  # type: ignore[no-untyped-def]
    runner = fake_runner({("fastboot", "-s", "SER1234", "getvar", "all"): (1, "", "FAILED")})
    with pytest.raises(PlatformToolError, match="no identity variables"):
        FastbootManager(FASTBOOT, runner=runner).get_variables("SER1234")


def test_fastboot_list_failure(fake_runner) -> None:  # type: ignore[no-untyped-def]
    runner = fake_runner({("fastboot", "devices"): subprocess.TimeoutExpired("fastboot", 15)})
    with pytest.raises(PlatformToolError, match="did not respond"):
        FastbootManager(FASTBOOT, runner=runner).list_devices()


BATTERY_OUTPUT = """\
Current Battery Service state:
  AC powered: false
  USB powered: true
  Wireless powered: false
  status: 2
  health: 3
  present: true
  level: 76
  scale: 100
  voltage: 4012
  temperature: 471
  technology: Li-ion
"""


def test_parse_battery_reads_health_and_temperature() -> None:
    health = parse_battery(BATTERY_OUTPUT)
    assert health.level == 76
    assert health.status == "charging"
    assert health.health == "overheat"
    assert health.temperature_c == 47.1
    assert health.voltage_mv == 4012
    assert health.technology == "Li-ion"
    assert health.plugged == "usb"
    assert health.is_concerning  # overheat and >= 45 C


def test_parse_battery_normal_is_not_concerning() -> None:
    health = parse_battery("  status: 3\n  health: 2\n  level: 80\n  temperature: 300\n")
    assert health.health == "good" and health.temperature_c == 30.0
    assert not health.is_concerning


def test_adb_battery_uses_dumpsys(fake_runner) -> None:  # type: ignore[no-untyped-def]
    runner = fake_runner(
        {("adb", "-s", "R58M123ABCD", "shell", "dumpsys", "battery"): (0, BATTERY_OUTPUT, "")}
    )
    manager = AdbManager(ADB, runner=runner)
    assert manager.battery("R58M123ABCD").level == 76
    assert manager.battery_level("R58M123ABCD") == 76


def test_fastboot_module_has_no_write_commands() -> None:
    import inspect

    import app.communication.fastboot_manager as module

    source = inspect.getsource(module.FastbootManager)
    for forbidden in (
        '"flash"',
        '"erase"',
        '"oem"',
        '"flashing"',
        '"boot"',
        '"update"',
        '"set_active"',
        '"format"',
    ):
        assert forbidden not in source
