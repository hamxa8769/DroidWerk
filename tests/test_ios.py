"""Read-only iOS identification over libimobiledevice (no real device)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.communication.ios_manager import (
    AppleService,
    IosToolError,
    marketing_name,
    parse_battery,
    parse_disk_usage,
    parse_ideviceinfo,
    validate_udid,
)
from app.core.logging_config import SensitiveValueRegistry

UDID = "a1b2c3d4000000000000000000000000000000ff"
TOOLS = {"idevice_id": Path("x/idevice_id"), "ideviceinfo": Path("x/ideviceinfo")}

INFO = "\n".join(
    [
        "DeviceName: Alex's iPhone",
        "ProductType: iPhone15,2",
        "ProductVersion: 17.4",
        "BuildVersion: 21E219",
        "CPUArchitecture: arm64e",
        "DeviceClass: iPhone",
        "SerialNumber: F2LABC123XYZ",  # must be dropped, not stored
        "PhoneNumber: +1 555 0100",  # not allow-listed
    ]
)
BATTERY = "BatteryCurrentCapacity: 82\nBatteryIsCharging: true\n"


def _service(responses, registry=None):  # type: ignore[no-untyped-def]
    from tests.conftest import FakeRunner

    return AppleService(TOOLS, runner=FakeRunner(responses), registry=registry)


def test_parse_ideviceinfo_allow_list() -> None:
    info = parse_ideviceinfo(INFO)
    assert info["ProductType"] == "iPhone15,2"
    assert info["DeviceName"] == "Alex's iPhone"
    assert "SerialNumber" not in info  # allow-list keeps identity only
    assert "PhoneNumber" not in info


def test_parse_battery() -> None:
    assert parse_battery(BATTERY) == (82, True)
    assert parse_battery("BatteryCurrentCapacity: 5\nBatteryIsCharging: false\n") == (5, False)
    assert parse_battery("nothing here") == (None, None)


def test_marketing_name_falls_back_to_identifier() -> None:
    assert marketing_name("iPhone15,2") == "iPhone 14 Pro"
    assert marketing_name("iPhone99,9") == "iPhone99,9"  # unknown -> raw identifier
    assert marketing_name(None) is None


def test_validate_udid_rejects_bad_input() -> None:
    assert validate_udid(UDID) == UDID
    with pytest.raises(IosToolError):
        validate_udid("..; rm -rf /")


def test_poll_reads_identity_and_battery() -> None:
    registry = SensitiveValueRegistry()
    service = _service(
        {
            ("idevice_id", "-l"): (0, UDID + "\n", ""),
            ("ideviceinfo", "-u", UDID): (0, INFO, ""),
            ("ideviceinfo", "-u", UDID, "-q", "com.apple.mobile.battery"): (0, BATTERY, ""),
        },
        registry,
    )
    assert service.available
    identities = service.poll()
    assert len(identities) == 1
    ios = identities[0]
    assert ios.display_name == "Alex's iPhone"
    assert ios.os_summary == "iOS 17.4 (21E219)"
    assert ios.battery_level == 82 and ios.battery_charging is True
    assert ios.error is None
    # The UDID is registered for redaction and only shown masked.
    assert registry.redact(UDID) != UDID
    assert ios.masked_udid.startswith("<udid:")


def test_poll_without_tools_is_empty() -> None:
    service = AppleService({}, runner=None)
    assert not service.available
    assert service.poll() == []


def test_read_identity_reports_error_when_locked() -> None:
    service = _service(
        {
            ("idevice_id", "-l"): (0, UDID + "\n", ""),
            ("ideviceinfo", "-u", UDID): (255, "", "ERROR: Could not connect to lockdownd"),
        }
    )
    identities = service.poll()
    assert len(identities) == 1
    assert identities[0].error is not None
    assert identities[0].product_type is None


def test_parse_disk_usage() -> None:
    assert parse_disk_usage(
        "TotalDiskCapacity: 128000000000\nTotalDataAvailable: 52000000000\n"
    ) == (
        128000000000,
        52000000000,
    )
    assert parse_disk_usage("nothing") == (None, None)


def test_poll_reads_storage() -> None:
    service = _service(
        {
            ("idevice_id", "-l"): (0, UDID + "\n", ""),
            ("ideviceinfo", "-u", UDID): (0, INFO, ""),
            ("ideviceinfo", "-u", UDID, "-q", "com.apple.mobile.battery"): (0, BATTERY, ""),
            ("ideviceinfo", "-u", UDID, "-q", "com.apple.disk_usage"): (
                0,
                "TotalDiskCapacity: 128000000000\nTotalDataAvailable: 52000000000\n",
                "",
            ),
        }
    )
    ios = service.poll()[0]
    assert ios.total_bytes == 128000000000
    assert ios.storage_summary == "52 / 128 GB free"


def test_backup_command_and_run(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from pathlib import Path

    from tests.conftest import FakeRunner

    tools = {**TOOLS, "idevicebackup2": Path("x/idevicebackup2")}
    dest = tmp_path / "iphone"
    runner = FakeRunner(
        {
            ("idevicebackup2", "-u", UDID, "backup", "--full", str(dest)): (
                0,
                "Backup Successful.",
                "",
            )
        }
    )
    service = AppleService(tools, runner=runner)
    assert service.backup_available
    assert service.backup_command(UDID, dest)[3:] == ["backup", "--full", str(dest)]
    ok, message = service.run_backup(UDID, dest)
    assert ok and "completed" in message


def test_backup_unavailable_without_tool() -> None:
    service = AppleService(TOOLS, runner=None)  # no idevicebackup2
    assert not service.backup_available
    with pytest.raises(IosToolError):
        service.backup_command(UDID, __import__("pathlib").Path("x"))


def test_battery_failure_does_not_block_identification() -> None:
    service = _service(
        {
            ("idevice_id", "-l"): (0, UDID + "\n", ""),
            ("ideviceinfo", "-u", UDID): (0, INFO, ""),
            # battery query missing -> FakeRunner returns a non-zero "unexpected command"
        }
    )
    ios = service.poll()[0]
    assert ios.product_type == "iPhone15,2"  # identity still read
    assert ios.battery_level is None  # battery just unavailable
