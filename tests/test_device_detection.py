"""USB discovery: parsing, grouping, hints, failures and connection monitoring."""

from __future__ import annotations

import json
import subprocess

import pytest

from app.communication.connection_monitor import ConnectionMonitor
from app.communication.usb_manager import (
    MockUsbBackend,
    UnsupportedPlatformBackend,
    UsbBackendError,
    UsbInterface,
    UsbManager,
    WindowsPnpBackend,
    group_pnp_entries,
)
from app.communication.usb_vendors import ModeHint, VendorKind, mode_hint_for, vendor_for
from app.core.device_manager import DeviceManager, device_record_from_usb
from app.database.database import DatabaseError
from app.database.repositories import DeviceRepository

SAMSUNG_PNP = [
    {
        "Name": "SAMSUNG Mobile USB Composite Device",
        "Manufacturer": "SAMSUNG Electronics Co., Ltd.",
        "PNPDeviceID": "USB\\VID_04E8&PID_6860\\R58M123ABCD",
        "Status": "OK",
        "ConfigManagerErrorCode": 0,
    },
    {
        "Name": "SAMSUNG Android ADB Interface",
        "Manufacturer": "SAMSUNG Electronics Co., Ltd.",
        "PNPDeviceID": "USB\\VID_04E8&PID_6860&MI_01\\6&1A2B3C4D&0&0001",
        "Status": "OK",
        "ConfigManagerErrorCode": 0,
    },
    {
        "Name": "SAMSUNG Mobile USB Modem",
        "Manufacturer": "SAMSUNG Electronics Co., Ltd.",
        "PNPDeviceID": "USB\\VID_04E8&PID_6860&MI_02\\6&1A2B3C4D&0&0002",
        "Status": "OK",
        "ConfigManagerErrorCode": 0,
    },
]


def _runner(stdout: str = "", returncode: int = 0, stderr: str = ""):  # type: ignore[no-untyped-def]
    def run(args, timeout):  # type: ignore[no-untyped-def]
        assert args[0] == "powershell.exe"
        return subprocess.CompletedProcess(args, returncode, stdout, stderr)

    return run


def _raising_runner(exc: BaseException):  # type: ignore[no-untyped-def]
    def run(args, timeout):  # type: ignore[no-untyped-def]
        raise exc

    return run


# ---------------------------------------------------------------- vendor & mode hints
def test_vendor_lookup_is_case_insensitive() -> None:
    info = vendor_for("04e8")
    assert info is not None and info.name == "Samsung" and info.kind is VendorKind.OEM


def test_chipset_vendor_is_labelled_as_chipset() -> None:
    info = vendor_for("0E8D")
    assert info is not None and info.kind is VendorKind.CHIPSET


def test_unknown_vendor_returns_none() -> None:
    assert vendor_for("046D") is None  # Logitech: not an Android vendor


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        (["Android Bootloader Interface"], ModeHint.FASTBOOT),
        (["Composite", "Android Composite ADB Interface"], ModeHint.ADB),
        (["Qualcomm HS-USB QDLoader 9008"], ModeHint.QUALCOMM_EDL),
        (["MediaTek PreLoader USB VCOM (Android)"], ModeHint.MTK_PRELOADER),
        (["Galaxy S10"], ModeHint.UNKNOWN),
        ([], ModeHint.UNKNOWN),
    ],
)
def test_mode_hint(names: list[str], expected: ModeHint) -> None:
    assert mode_hint_for(names) is expected


# ---------------------------------------------------------------- Windows PnP parsing
def test_parse_groups_interfaces_under_parent(registry) -> None:  # type: ignore[no-untyped-def]
    backend = WindowsPnpBackend(runner=_runner(json.dumps(SAMSUNG_PNP)), registry=registry)
    devices = backend.list_devices()
    assert len(devices) == 1
    phone = devices[0]
    assert phone.vid_pid == "04E8:6860"
    assert phone.serial == "R58M123ABCD"
    assert [i.name for i in phone.interfaces] == [
        "SAMSUNG Android ADB Interface",
        "SAMSUNG Mobile USB Modem",
    ]
    assert phone.mode_hint is ModeHint.ADB
    assert phone.is_android_candidate
    assert phone.driver_state == "OK"


def test_parse_registers_serial_for_redaction(registry) -> None:  # type: ignore[no-untyped-def]
    WindowsPnpBackend(runner=_runner(json.dumps(SAMSUNG_PNP)), registry=registry).list_devices()
    assert "R58M123ABCD" not in registry.redact("device R58M123ABCD connected")


def test_parse_single_object_output(registry) -> None:  # type: ignore[no-untyped-def]
    backend = WindowsPnpBackend(runner=_runner(json.dumps(SAMSUNG_PNP[0])), registry=registry)
    assert len(backend.list_devices()) == 1


def test_parse_empty_output_means_no_devices(registry) -> None:  # type: ignore[no-untyped-def]
    assert WindowsPnpBackend(runner=_runner("  \n"), registry=registry).list_devices() == []


def test_generated_instance_id_is_not_a_serial(registry) -> None:  # type: ignore[no-untyped-def]
    entry = {"Name": "Hub", "PNPDeviceID": "USB\\VID_8087&PID_0026\\5&2C8A&0&14"}
    (device,) = group_pnp_entries([entry], registry)
    assert device.serial is None
    assert not device.is_android_candidate


def test_non_usb_and_malformed_ids_are_skipped(registry) -> None:  # type: ignore[no-untyped-def]
    entries = [{"PNPDeviceID": "USB\\ROOT_HUB30\\4&1"}, {"PNPDeviceID": None}, {"Name": "x"}]
    assert group_pnp_entries(entries, registry) == []


def test_missing_driver_on_interface_is_reported(registry) -> None:  # type: ignore[no-untyped-def]
    entries = [
        {"Name": "Pixel", "PNPDeviceID": "USB\\VID_18D1&PID_4EE7\\ABC123456"},
        {
            "Name": "ADB Interface",
            "PNPDeviceID": "USB\\VID_18D1&PID_4EE7&MI_01\\6&X&0&1",
            "ConfigManagerErrorCode": 28,
        },
    ]
    (device,) = group_pnp_entries(entries, registry)
    assert device.driver_state == "Driver missing"


def test_other_problem_code_is_reported(device_factory) -> None:  # type: ignore[no-untyped-def]
    assert device_factory(problem_code=10).driver_state == "Problem (code 10)"


def test_identical_phones_do_not_share_interfaces(registry) -> None:  # type: ignore[no-untyped-def]
    entries = [
        {"Name": "Phone A", "PNPDeviceID": "USB\\VID_2717&PID_FF48\\SERIALAAAA"},
        {"Name": "Phone B", "PNPDeviceID": "USB\\VID_2717&PID_FF48\\SERIALBBBB"},
        {"Name": "ADB Interface", "PNPDeviceID": "USB\\VID_2717&PID_FF48&MI_01\\6&Y&0&1"},
    ]
    devices = group_pnp_entries(entries, registry)
    assert len(devices) == 2
    assert all(d.interfaces == () for d in devices)


# ---------------------------------------------------------------- backend failures
@pytest.mark.parametrize(
    ("runner", "message"),
    [
        (_raising_runner(FileNotFoundError()), "PowerShell was not found"),
        (_raising_runner(subprocess.TimeoutExpired("powershell", 20)), "timed out"),
        (_raising_runner(PermissionError("denied")), "Could not start PowerShell"),
        (_runner(returncode=1, stderr="Get-CimInstance : Access denied\nmore"), "Access denied"),
        (_runner("not json"), "Unexpected PowerShell output"),
        (_runner("[1, 2]"), "expected JSON objects"),
    ],
)
def test_backend_errors_are_explained(runner, message: str, registry) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(UsbBackendError, match=message):
        WindowsPnpBackend(runner=runner, registry=registry).list_devices()


def test_manager_turns_backend_error_into_failed_result() -> None:
    manager = UsbManager(MockUsbBackend(UsbBackendError("USB stack unavailable")))
    result = manager.scan()
    assert not result.success
    assert result.error == "USB stack unavailable"
    assert result.to_dict()["success"] is False
    assert result.message.startswith("USB scan failed")


def test_manager_contains_unexpected_backend_crash() -> None:
    result = UsbManager(MockUsbBackend(ZeroDivisionError("boom"))).scan()
    assert not result.success and "Internal error" in (result.error or "")


def test_unsupported_platform_backend_fails_clearly() -> None:
    result = UsbManager(UnsupportedPlatformBackend("linux")).scan()
    assert not result.success and "not implemented for 'linux'" in (result.error or "")


def test_scan_result_structure(device_factory) -> None:  # type: ignore[no-untyped-def]
    other = device_factory(vid="046D", pid="C52B", instance="6&X&0&1", name="Receiver")
    result = UsbManager(MockUsbBackend([device_factory(), other])).scan()
    data = result.to_dict()
    assert data["operation"] == "usb_discovery"
    assert data["success"] is True and data["error"] is None
    assert len(data["devices"]) == 2
    assert len(result.android_devices) == 1
    assert "R58M00TESTSERIAL" not in json.dumps(data)


# ---------------------------------------------------------------- connection monitor
def test_monitor_reports_arrival_and_removal(device_factory) -> None:  # type: ignore[no-untyped-def]
    phone = device_factory()
    backend = MockUsbBackend([], [phone], [phone], [])
    monitor = ConnectionMonitor(UsbManager(backend))
    _, change = monitor.poll()
    assert not change.has_changes
    _, change = monitor.poll()
    assert change.arrived == (phone,)
    _, change = monitor.poll()
    assert not change.has_changes
    _, change = monitor.poll()
    assert change.removed == (phone,)


def test_interrupted_scan_does_not_fake_disconnect(device_factory) -> None:  # type: ignore[no-untyped-def]
    phone = device_factory()
    backend = MockUsbBackend([phone], UsbBackendError("cable glitch"), [phone])
    monitor = ConnectionMonitor(UsbManager(backend))
    monitor.poll()
    result, change = monitor.poll()
    assert not result.success
    assert not change.has_changes
    assert monitor.known_devices == (phone,)
    _, change = monitor.poll()
    assert not change.has_changes


# ---------------------------------------------------------------- device manager
def test_device_manager_records_android_arrivals_once(db, device_factory) -> None:  # type: ignore[no-untyped-def]
    phone = device_factory()
    mouse = device_factory(vid="046D", pid="C52B", instance="6&M&0&1", name="Mouse")
    repo = DeviceRepository(db)
    manager = DeviceManager(ConnectionMonitor(UsbManager(MockUsbBackend([phone, mouse]))), repo)
    first = manager.refresh()
    second = manager.refresh()
    assert first.recorded == 1 and second.recorded == 0
    (record,) = repo.recent()
    assert record.manufacturer == "Samsung"
    assert record.model is None  # never invented from USB data


def test_device_record_uses_chipset_column_for_chipset_vendor(device_factory) -> None:  # type: ignore[no-untyped-def]
    mtk = device_factory(
        vid="0E8D",
        pid="2000",
        instance="5&Z&0&2",
        name="MediaTek PreLoader USB VCOM",
        interfaces=(UsbInterface("x"),),
    )
    record = device_record_from_usb(mtk)
    assert record.manufacturer is None
    assert record.chipset == "MediaTek"
    assert record.connection_mode == "usb:mtk_preloader"


def test_device_manager_reports_storage_failure(device_factory) -> None:  # type: ignore[no-untyped-def]
    class BrokenRepo:
        def add(self, record):  # type: ignore[no-untyped-def]
            raise DatabaseError("disk full")

    manager = DeviceManager(
        ConnectionMonitor(UsbManager(MockUsbBackend([device_factory()]))),
        BrokenRepo(),  # type: ignore[arg-type]
    )
    outcome = manager.refresh()
    assert outcome.scan.success
    assert outcome.recorded == 0
    assert outcome.storage_error == "disk full"
