"""Workspace backups, scheduled restore and history export."""

from __future__ import annotations

import csv
import zipfile
from pathlib import Path

import pytest

from app.core.backup_manager import DB_ENTRY, BackupError, BackupManager
from app.core.configuration import AppPaths
from app.core.history_export import export_history_csv
from app.database.database import Database
from app.database.models import DeviceRecord, OperationStatus, utc_now
from app.database.repositories import DeviceRepository, OperationRepository


@pytest.fixture
def workspace(tmp_path: Path):  # type: ignore[no-untyped-def]
    paths = AppPaths.from_root(tmp_path)
    paths.ensure()
    db = Database(paths.database_file)
    db.open()
    DeviceRepository(db).add(
        DeviceRecord(None, "Google", "Pixel 7", None, "15", None, "adb", utc_now())
    )
    (paths.reports_dir / "diagnostic-1.html").write_text("<html>report</html>", encoding="utf-8")
    yield paths, db
    db.close()


def test_create_list_and_verify(workspace) -> None:  # type: ignore[no-untyped-def]
    paths, db = workspace
    manager = BackupManager(paths)
    info = manager.create(db)
    assert info.path.is_file() and info.files == 2
    assert [b.path for b in manager.backups()] == [info.path]
    assert manager.verify(info.path) == []
    with zipfile.ZipFile(info.path) as zf:
        assert DB_ENTRY in zf.namelist() and "reports/diagnostic-1.html" in zf.namelist()


def test_tampered_backup_fails_verification(workspace) -> None:  # type: ignore[no-untyped-def]
    paths, db = workspace
    manager = BackupManager(paths)
    good = manager.create(db).path
    tampered = good.with_name("droidwerk-backup-tampered.zip")
    with zipfile.ZipFile(good) as src, zipfile.ZipFile(tampered, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            dst.writestr(name, b"evil" if name.startswith("reports/") else data)
    assert any("Checksum mismatch" in p for p in manager.verify(tampered))
    with pytest.raises(BackupError, match="failed verification"):
        manager.schedule_restore(tampered)


def test_non_backup_files_are_rejected_and_skipped(workspace) -> None:  # type: ignore[no-untyped-def]
    paths, _ = workspace
    manager = BackupManager(paths)
    manager.backups_dir.mkdir(parents=True, exist_ok=True)
    junk = manager.backups_dir / "droidwerk-backup-junk.zip"
    junk.write_bytes(b"not a zip")
    assert manager.backups() == []
    with pytest.raises(BackupError, match="Not a DroidWerk backup"):
        manager.info(junk)


def test_scheduled_restore_round_trip(workspace) -> None:  # type: ignore[no-untyped-def]
    paths, db = workspace
    manager = BackupManager(paths)
    backup = manager.create(db).path
    DeviceRepository(db).add(DeviceRecord(None, "Later", None, None, None, None, "usb", utc_now()))
    assert DeviceRepository(db).count() == 2
    manager.schedule_restore(backup)
    assert manager.pending_restore() == backup.resolve()
    db.close()

    message = manager.apply_pending_restore()
    assert message and "Restored" in message
    assert manager.pending_restore() is None
    assert paths.database_file.with_name("droidwerk.db.pre-restore").is_file()
    reopened = Database(paths.database_file)
    reopened.open()
    assert DeviceRepository(reopened).count() == 1
    reopened.close()


def test_restore_with_missing_archive_changes_nothing(workspace) -> None:  # type: ignore[no-untyped-def]
    paths, db = workspace
    manager = BackupManager(paths)
    backup = manager.create(db).path
    manager.schedule_restore(backup)
    backup.unlink()
    with pytest.raises(BackupError, match="skipped"):
        manager.apply_pending_restore()
    assert manager.pending_restore() is None
    assert manager.apply_pending_restore() is None


def test_delete_only_inside_backups_folder(workspace, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    paths, db = workspace
    manager = BackupManager(paths)
    backup = manager.create(db).path
    outside = tmp_path / "outside.zip"
    outside.write_bytes(b"x")
    with pytest.raises(BackupError, match="outside"):
        manager.delete(outside)
    manager.delete(backup)
    assert not backup.exists() and outside.exists()


def test_backup_without_database_fails(tmp_path: Path) -> None:
    paths = AppPaths.from_root(tmp_path)
    paths.ensure()
    with pytest.raises(BackupError):
        BackupManager(paths).create()


def test_history_csv_export(db, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    devices, ops = DeviceRepository(db), OperationRepository(db)
    devices.add(
        DeviceRecord(None, "Google", "Pixel 7", "Google GS201", "15", "AP4A", "adb", utc_now())
    )
    op_id = ops.start("reboot:recovery")
    ops.finish(op_id, OperationStatus.SUCCEEDED, result="Device is now in recovery mode.")
    target = tmp_path / "history.csv"
    assert export_history_csv(target, devices, ops) == (1, 1)
    rows = list(csv.reader(target.open(encoding="utf-8-sig")))
    assert rows[0][0] == "record"
    assert rows[1][:5] == ["device", "1", rows[1][2], "Google", "Pixel 7"]
    assert rows[2][0] == "operation" and rows[2][4] == "succeeded"
