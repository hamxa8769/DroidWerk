"""Repositories: the only code that writes SQL for each table.

Services depend on these classes (injected), never on raw SQL, so storage can be tested and
changed independently of business logic.
"""

from __future__ import annotations

import sqlite3

from app.database.database import Database, DatabaseError
from app.database.models import (
    DeviceRecord,
    DiagnosticRecord,
    FirmwareRecord,
    OperationRecord,
    OperationStatus,
    PluginRecord,
    VerificationStatus,
    utc_now,
)


def _inserted_id(cursor: sqlite3.Cursor) -> int:
    if cursor.lastrowid is None:
        raise DatabaseError("Insert did not return a row id")
    return int(cursor.lastrowid)


class DeviceRepository:
    """Persistence for device sightings."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def add(self, record: DeviceRecord) -> int:
        """Insert a sighting and return its id."""
        with self._db.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO devices (manufacturer, model, chipset, android_version, "
                "build_number, connection_mode, detected_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    record.manufacturer,
                    record.model,
                    record.chipset,
                    record.android_version,
                    record.build_number,
                    record.connection_mode,
                    record.detected_at,
                ),
            )
            return _inserted_id(cur)

    def get(self, device_id: int) -> DeviceRecord | None:
        """Return one sighting or ``None``."""
        rows = self._db.query("SELECT * FROM devices WHERE id = ?", (device_id,))
        return self._to_record(rows[0]) if rows else None

    def recent(self, limit: int = 50) -> list[DeviceRecord]:
        """Most recent sightings first."""
        rows = self._db.query(
            "SELECT * FROM devices ORDER BY detected_at DESC, id DESC LIMIT ?", (limit,)
        )
        return [self._to_record(r) for r in rows]

    def count(self) -> int:
        """Total number of sightings."""
        return int(self._db.query("SELECT COUNT(*) AS n FROM devices")[0]["n"])

    @staticmethod
    def _to_record(row: sqlite3.Row) -> DeviceRecord:
        return DeviceRecord(
            id=row["id"],
            manufacturer=row["manufacturer"],
            model=row["model"],
            chipset=row["chipset"],
            android_version=row["android_version"],
            build_number=row["build_number"],
            connection_mode=row["connection_mode"],
            detected_at=row["detected_at"],
        )


class FirmwareRepository:
    """Persistence for firmware package records."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def add(self, record: FirmwareRecord) -> int:
        """Insert a firmware record and return its id."""
        with self._db.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO firmware (manufacturer, model, version, region, package_path, "
                "checksum, source, verification_status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record.manufacturer,
                    record.model,
                    record.version,
                    record.region,
                    record.package_path,
                    record.checksum,
                    record.source,
                    record.verification_status.value,
                ),
            )
            return _inserted_id(cur)

    def all(self) -> list[FirmwareRecord]:
        """Every firmware record, grouped by manufacturer and model."""
        rows = self._db.query("SELECT * FROM firmware ORDER BY manufacturer, model, version")
        return [self._to_record(r) for r in rows]

    def get(self, firmware_id: int) -> FirmwareRecord | None:
        """One record or ``None``."""
        rows = self._db.query("SELECT * FROM firmware WHERE id = ?", (firmware_id,))
        return self._to_record(rows[0]) if rows else None

    def find_by_checksum(self, checksum: str) -> FirmwareRecord | None:
        """The record with this SHA-256, if the package was already imported."""
        rows = self._db.query("SELECT * FROM firmware WHERE checksum = ?", (checksum,))
        return self._to_record(rows[0]) if rows else None

    def set_status(self, firmware_id: int, status: VerificationStatus) -> None:
        """Update the verification status."""
        with self._db.transaction() as conn:
            cur = conn.execute(
                "UPDATE firmware SET verification_status = ? WHERE id = ?",
                (status.value, firmware_id),
            )
            if cur.rowcount != 1:
                raise DatabaseError(f"Firmware {firmware_id} not found")

    def delete(self, firmware_id: int) -> None:
        """Remove a record (the file is handled by the caller)."""
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM firmware WHERE id = ?", (firmware_id,))

    @staticmethod
    def _to_record(r: sqlite3.Row) -> FirmwareRecord:
        return FirmwareRecord(
            id=r["id"],
            manufacturer=r["manufacturer"],
            model=r["model"],
            version=r["version"],
            region=r["region"],
            package_path=r["package_path"],
            checksum=r["checksum"],
            source=r["source"],
            verification_status=VerificationStatus(r["verification_status"]),
        )

    def count(self) -> int:
        """Total number of firmware records."""
        return int(self._db.query("SELECT COUNT(*) AS n FROM firmware")[0]["n"])


class OperationRepository:
    """Persistence for the operation history."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def start(self, operation_type: str, device_id: int | None = None) -> int:
        """Record a new running operation and return its id."""
        with self._db.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO operations (device_id, operation_type, status, started_at) "
                "VALUES (?, ?, ?, ?)",
                (device_id, operation_type, OperationStatus.RUNNING.value, utc_now()),
            )
            return _inserted_id(cur)

    def finish(
        self,
        operation_id: int,
        status: OperationStatus,
        result: str | None = None,
        error_message: str | None = None,
    ) -> None:
        """Close an operation with a terminal status.

        Raises:
            ValueError: if ``status`` is not terminal.
            DatabaseError: if the operation does not exist.
        """
        if status in (OperationStatus.PENDING, OperationStatus.RUNNING):
            raise ValueError(f"{status} is not a terminal status")
        with self._db.transaction() as conn:
            cur = conn.execute(
                "UPDATE operations SET status = ?, completed_at = ?, result = ?, "
                "error_message = ? WHERE id = ?",
                (status.value, utc_now(), result, error_message, operation_id),
            )
            if cur.rowcount != 1:
                raise DatabaseError(f"Operation {operation_id} not found")

    def recent(self, limit: int = 20) -> list[OperationRecord]:
        """Most recent operations first."""
        rows = self._db.query(
            "SELECT * FROM operations ORDER BY started_at DESC, id DESC LIMIT ?", (limit,)
        )
        return [
            OperationRecord(
                id=r["id"],
                device_id=r["device_id"],
                operation_type=r["operation_type"],
                status=OperationStatus(r["status"]),
                started_at=r["started_at"],
                completed_at=r["completed_at"],
                result=r["result"],
                error_message=r["error_message"],
            )
            for r in rows
        ]


class DiagnosticRepository:
    """Persistence for diagnostic report references."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def add(self, device_id: int | None, diagnostic_type: str, report_path: str) -> int:
        """Record a generated report and return its id."""
        with self._db.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO diagnostics (device_id, diagnostic_type, report_path, created_at) "
                "VALUES (?, ?, ?, ?)",
                (device_id, diagnostic_type, report_path, utc_now()),
            )
            return _inserted_id(cur)

    def recent(self, limit: int = 20) -> list[DiagnosticRecord]:
        """Most recent reports first."""
        rows = self._db.query(
            "SELECT * FROM diagnostics ORDER BY created_at DESC, id DESC LIMIT ?", (limit,)
        )
        return [
            DiagnosticRecord(
                id=r["id"],
                device_id=r["device_id"],
                diagnostic_type=r["diagnostic_type"],
                report_path=r["report_path"],
                created_at=r["created_at"],
            )
            for r in rows
        ]


class PluginRepository:
    """Persistence for the plugin registry."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def upsert(self, plugin_name: str, version: str, status: str, enabled: bool = True) -> None:
        """Insert or update a plugin's registry entry."""
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO plugins (plugin_name, version, enabled, status) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(plugin_name) DO UPDATE SET version = excluded.version, "
                "enabled = excluded.enabled, status = excluded.status",
                (plugin_name, version, int(enabled), status),
            )

    def all(self) -> list[PluginRecord]:
        """All registered plugins by name."""
        rows = self._db.query("SELECT * FROM plugins ORDER BY plugin_name")
        return [
            PluginRecord(
                id=r["id"],
                plugin_name=r["plugin_name"],
                version=r["version"],
                enabled=bool(r["enabled"]),
                status=r["status"],
            )
            for r in rows
        ]


class SettingsRepository:
    """Key/value settings storage (implements ``SettingsStore``)."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def get(self, key: str) -> str | None:
        """Return the stored value or ``None``."""
        rows = self._db.query("SELECT value FROM settings WHERE key = ?", (key,))
        return str(rows[0]["value"]) if rows else None

    def set(self, key: str, value: str) -> None:
        """Insert or replace a value."""
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    def all(self) -> dict[str, str]:
        """Every stored setting."""
        return {r["key"]: r["value"] for r in self._db.query("SELECT key, value FROM settings")}
