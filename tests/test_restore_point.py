"""Pre-flash safety backup (restore point)."""

from __future__ import annotations

import json
from pathlib import Path

from app.core.android_service import AndroidIdentity
from app.database.models import FirmwareRecord, VerificationStatus
from app.recovery.restore_point import RestorePointManager, restore_point_from_identity

IDENT = AndroidIdentity(
    serial="SECRET-SERIAL-123",
    source="adb",
    state="device",
    manufacturer="Google",
    model="Pixel 7",
    codename="panther",
    android_version="14",
    build_id="UP1A.231005.007",
    build_display="UP1A.231005.007 release-keys",
    current_slot="a",
)


def test_restore_point_omits_serial() -> None:
    point = restore_point_from_identity(IDENT)
    assert point.device == IDENT.masked_serial
    assert "SECRET-SERIAL-123" not in json.dumps(point.__dict__)
    assert point.build_id == "UP1A.231005.007"
    assert point.summary().startswith("Pixel 7 · UP1A.231005.007")


def test_capture_writes_file_without_serial(tmp_path: Path) -> None:
    manager = RestorePointManager(tmp_path)
    point, path = manager.capture(IDENT)
    assert path.is_file()
    text = path.read_text(encoding="utf-8")
    assert "SECRET-SERIAL-123" not in text
    assert "panther" in text
    assert manager.recent()[0].build_id == point.build_id


def _record(version: str, path: str) -> FirmwareRecord:
    return FirmwareRecord(
        id=1,
        manufacturer="Google",
        model="Pixel 7",
        version=version,
        region=None,
        package_path=path,
        checksum="0" * 64,
        source="https://dl.google.com",
        verification_status=VerificationStatus.VERIFIED,
    )


def test_restore_image_match_by_build_and_codename() -> None:
    match = _record("UP1A.231005.007", "/fw/panther-up1a.231005.007-factory-x.zip")
    other = _record("TQ3A.230805.001", "/fw/cheetah-tq3a.230805.001-factory-y.zip")
    found = RestorePointManager.restore_image_in_library(IDENT, [other, match])
    assert found is match
    assert RestorePointManager.restore_image_in_library(IDENT, [other]) is None
