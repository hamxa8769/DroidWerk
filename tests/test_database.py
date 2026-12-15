"""SQLite schema, repositories, settings and failure handling."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.core.configuration import AppPaths, Settings
from app.database.database import SCHEMA_VERSION, Database, DatabaseError
from app.database.models import (
    DeviceRecord,
    FirmwareRecord,
    OperationStatus,
    VerificationStatus,
    utc_now,
)
from app.database.repositories import (
    DeviceRepository,
    DiagnosticRepository,
    FirmwareRepository,
    OperationRepository,
    PluginRepository,
    SettingsRepository,
)

EXPECTED_COLUMNS = {
    "devices": [
        "id",
        "manufacturer",
        "model",
        "chipset",
        "android_version",
        "build_number",
        "connection_mode",
        "detected_at",
    ],
    "firmware": [
        "id",
        "manufacturer",
        "model",
        "version",
        "region",
        "package_path",
        "checksum",
        "source",
        "verification_status",
    ],
    "operations": [
        "id",
        "device_id",
        "operation_type",
        "status",
        "started_at",
        "completed_at",
        "result",
        "error_message",
    ],
    "diagnostics": ["id", "device_id", "diagnostic_type", "report_path", "created_at"],
    "plugins": ["id", "plugin_name", "version", "enabled", "status"],
    "settings": ["key", "value"],
}


@pytest.mark.parametrize("table", sorted(EXPECTED_COLUMNS))
def test_schema_matches_specification(db: Database, table: str) -> None:
    assert db.table_columns(table) == EXPECTED_COLUMNS[table]


def test_schema_version_is_set(db: Database) -> None:
    assert db.schema_version() == SCHEMA_VERSION


def test_reopening_file_database_is_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "dw.db"
    first = Database(path)
    first.open()
    DeviceRepository(first).add(_device())
    first.close()
    second = Database(path)
    second.open()
    assert DeviceRepository(second).count() == 1
    second.close()


def _device(**overrides: object) -> DeviceRecord:
    values: dict[str, object] = {
        "id": None,
        "manufacturer": "Samsung",
        "model": None,
        "chipset": None,
        "android_version": None,
        "build_number": None,
        "connection_mode": "usb:adb",
        "detected_at": utc_now(),
    }
    values.update(overrides)
    return DeviceRecord(**values)  # type: ignore[arg-type]


def test_device_repository_roundtrip(db: Database) -> None:
    repo = DeviceRepository(db)
    new_id = repo.add(_device())
    record = repo.get(new_id)
    assert record is not None and record.manufacturer == "Samsung"
    assert repo.get(9999) is None
    assert repo.count() == 1


def test_firmware_repository_roundtrip(db: Database) -> None:
    repo = FirmwareRepository(db)
    repo.add(
        FirmwareRecord(
            None,
            "Samsung",
            "SM-X",
            "1.0",
            "EU",
            "/fw.zip",
            None,
            "official",
            VerificationStatus.UNVERIFIED,
        )
    )
    (record,) = repo.all()
    assert record.verification_status is VerificationStatus.UNVERIFIED
    assert repo.count() == 1


def test_firmware_rejects_unknown_verification_status(db: Database) -> None:
    with pytest.raises(DatabaseError), db.transaction() as conn:
        conn.execute(
            "INSERT INTO firmware (manufacturer, model, version, package_path, "
            "verification_status) VALUES ('a', 'b', 'c', 'd', 'trust-me')"
        )


def test_operation_lifecycle(db: Database) -> None:
    repo = OperationRepository(db)
    op_id = repo.start("usb_discovery")
    assert repo.recent()[0].status is OperationStatus.RUNNING
    repo.finish(op_id, OperationStatus.FAILED, error_message="cable removed")
    record = repo.recent()[0]
    assert record.status is OperationStatus.FAILED
    assert record.error_message == "cable removed"
    assert record.completed_at is not None


def test_operation_finish_requires_terminal_status(db: Database) -> None:
    repo = OperationRepository(db)
    op_id = repo.start("x")
    with pytest.raises(ValueError):
        repo.finish(op_id, OperationStatus.RUNNING)


def test_operation_finish_unknown_id(db: Database) -> None:
    with pytest.raises(DatabaseError, match="not found"):
        OperationRepository(db).finish(42, OperationStatus.CANCELLED)


def test_diagnostic_and_plugin_repositories(db: Database) -> None:
    DiagnosticRepository(db).add(None, "boot", "data/reports/r.json")
    assert DiagnosticRepository(db).recent()[0].diagnostic_type == "boot"
    plugins = PluginRepository(db)
    plugins.upsert("samsung", "0.1.0", "planned", enabled=False)
    plugins.upsert("samsung", "0.2.0", "loaded")
    (record,) = plugins.all()
    assert record.version == "0.2.0" and record.enabled and record.status == "loaded"


def test_transaction_rolls_back_on_error(db: Database) -> None:
    repo = DeviceRepository(db)
    with pytest.raises(RuntimeError), db.transaction() as conn:
        conn.execute("INSERT INTO devices (connection_mode, detected_at) VALUES ('usb', 'now')")
        raise RuntimeError("abort")
    assert repo.count() == 0


def test_sqlite_errors_are_wrapped(db: Database) -> None:
    with pytest.raises(DatabaseError):
        db.query("SELECT * FROM missing_table")


def test_using_closed_database_fails() -> None:
    database = Database(":memory:")
    with pytest.raises(DatabaseError, match="not open"):
        database.query("SELECT 1")


def test_corrupt_database_file_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "broken.db"
    path.write_bytes(b"this is not a sqlite database" * 100)
    with pytest.raises(DatabaseError, match="Cannot open database"):
        Database(path).open()


def test_newer_schema_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "future.db"
    conn = sqlite3.connect(path)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 5}")
    conn.close()
    with pytest.raises(DatabaseError, match="newer"):
        Database(path).open()


def test_invalid_table_name_rejected(db: Database) -> None:
    with pytest.raises(ValueError):
        db.table_columns("devices; DROP TABLE devices")


# ---------------------------------------------------------------- settings & paths
def test_settings_defaults_are_safe(db: Database) -> None:
    settings = Settings.load(SettingsRepository(db))
    assert settings.dry_run is True
    assert settings.auto_refresh is True
    assert settings.log_level == "INFO"


def test_settings_roundtrip_and_clamping(db: Database) -> None:
    store = SettingsRepository(db)
    settings = Settings.load(store)
    settings.usb_poll_interval_ms = 10
    settings.auto_refresh = False
    settings.log_level = "DEBUG"
    settings.save()
    reloaded = Settings.load(store)
    assert reloaded.usb_poll_interval_ms == Settings.MIN_POLL_MS
    assert reloaded.auto_refresh is False
    assert reloaded.log_level == "DEBUG"


def test_settings_ignore_corrupt_values(db: Database) -> None:
    store = SettingsRepository(db)
    store.set("usb_poll_interval_ms", "fast")
    store.set("log_level", "LOUD")
    settings = Settings.load(store)
    assert settings.usb_poll_interval_ms == 3000
    assert settings.log_level == "INFO"


def test_settings_reject_invalid_level(db: Database) -> None:
    settings = Settings.load(SettingsRepository(db))
    settings.log_level = "LOUD"
    with pytest.raises(ValueError):
        settings.save()


def test_settings_without_store_cannot_save() -> None:
    with pytest.raises(RuntimeError):
        Settings().save()


def test_app_paths_layout(tmp_path: Path) -> None:
    paths = AppPaths.from_root(tmp_path)
    paths.ensure()
    for directory in (paths.firmware_dir, paths.drivers_dir, paths.reports_dir, paths.logs_dir):
        assert directory.is_dir()
    assert paths.database_file.parent == paths.data_dir
