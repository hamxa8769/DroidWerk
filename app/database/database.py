"""SQLite connection management and schema migrations.

The schema is versioned with ``PRAGMA user_version``. Each entry of :data:`MIGRATIONS` moves
the database one version forward inside a transaction, so an interrupted upgrade never leaves
a half-migrated file behind.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.core.logging_config import get_logger

log = get_logger("database")


class DatabaseError(RuntimeError):
    """Raised when the database cannot be opened, migrated or queried."""


SCHEMA_V1 = """
CREATE TABLE devices (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    manufacturer     TEXT,
    model            TEXT,
    chipset          TEXT,
    android_version  TEXT,
    build_number     TEXT,
    connection_mode  TEXT NOT NULL,
    detected_at      TEXT NOT NULL
);

CREATE TABLE firmware (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    manufacturer         TEXT NOT NULL,
    model                TEXT NOT NULL,
    version              TEXT NOT NULL,
    region               TEXT,
    package_path         TEXT NOT NULL,
    checksum             TEXT,
    source               TEXT,
    verification_status  TEXT NOT NULL DEFAULT 'unverified'
        CHECK (verification_status IN ('unverified', 'verified', 'failed'))
);

CREATE TABLE operations (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id       INTEGER REFERENCES devices(id) ON DELETE SET NULL,
    operation_type  TEXT NOT NULL,
    status          TEXT NOT NULL
        CHECK (status IN ('pending', 'running', 'succeeded', 'failed', 'cancelled')),
    started_at      TEXT NOT NULL,
    completed_at    TEXT,
    result          TEXT,
    error_message   TEXT
);

CREATE TABLE diagnostics (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id        INTEGER REFERENCES devices(id) ON DELETE SET NULL,
    diagnostic_type  TEXT NOT NULL,
    report_path      TEXT NOT NULL,
    created_at       TEXT NOT NULL
);

CREATE TABLE plugins (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    plugin_name  TEXT NOT NULL UNIQUE,
    version      TEXT NOT NULL,
    enabled      INTEGER NOT NULL DEFAULT 1,
    status       TEXT NOT NULL
);

CREATE TABLE settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

CREATE INDEX idx_operations_started ON operations(started_at DESC);
CREATE INDEX idx_devices_detected   ON devices(detected_at DESC);
"""

#: Ordered migrations. Index ``i`` upgrades the schema from version ``i`` to ``i + 1``.
MIGRATIONS: tuple[str, ...] = (SCHEMA_V1,)
SCHEMA_VERSION = len(MIGRATIONS)


class Database:
    """Thread-safe wrapper around one SQLite connection.

    Args:
        path: Database file, or ``":memory:"`` for tests.
    """

    def __init__(self, path: Path | str) -> None:
        self._path = str(path)
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None

    @property
    def path(self) -> str:
        """The database location as given to the constructor."""
        return self._path

    def open(self) -> None:
        """Open the connection and apply pending migrations.

        Raises:
            DatabaseError: if the file cannot be opened or is not a valid database.
        """
        if self._conn is not None:
            return
        try:
            if self._path != ":memory:":
                Path(self._path).parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self._path, check_same_thread=False, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA journal_mode = WAL" if self._path != ":memory:" else "SELECT 1")
            self._conn = conn
            self._migrate()
        except (sqlite3.Error, OSError) as exc:
            self.close()
            raise DatabaseError(f"Cannot open database at {self._path}: {exc}") from exc
        log.info("Database ready", extra={"ctx": {"schema_version": SCHEMA_VERSION}})

    def close(self) -> None:
        """Close the connection if it is open."""
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def _require(self) -> sqlite3.Connection:
        if self._conn is None:
            raise DatabaseError("Database is not open")
        return self._conn

    def schema_version(self) -> int:
        """Return the current ``PRAGMA user_version``."""
        with self._lock:
            return int(self._require().execute("PRAGMA user_version").fetchone()[0])

    def _migrate(self) -> None:
        current = self.schema_version()
        if current > SCHEMA_VERSION:
            raise DatabaseError(
                f"Database schema v{current} is newer than this app supports (v{SCHEMA_VERSION})"
            )
        for version in range(current, SCHEMA_VERSION):
            with self.transaction() as conn:
                for statement in MIGRATIONS[version].split(";"):
                    if statement.strip():
                        conn.execute(statement)
                conn.execute(f"PRAGMA user_version = {version + 1}")
            log.info("Applied migration", extra={"ctx": {"to_version": version + 1}})

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Run statements atomically; roll back on any exception.

        Raises:
            DatabaseError: wrapping any ``sqlite3.Error`` raised inside the block.
        """
        with self._lock:
            conn = self._require()
            conn.execute("BEGIN")
            try:
                yield conn
            except sqlite3.Error as exc:
                conn.execute("ROLLBACK")
                raise DatabaseError(str(exc)) from exc
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            else:
                conn.execute("COMMIT")

    def query(self, sql: str, params: tuple[object, ...] = ()) -> list[sqlite3.Row]:
        """Run a read-only query and return all rows."""
        with self._lock:
            try:
                return list(self._require().execute(sql, params).fetchall())
            except sqlite3.Error as exc:
                raise DatabaseError(str(exc)) from exc

    def backup_to(self, target: Path) -> None:
        """Write a consistent snapshot of the live database to ``target`` (SQLite backup API)."""
        with self._lock:
            conn = self._require()
            dest = sqlite3.connect(target)
            try:
                conn.backup(dest)
            except sqlite3.Error as exc:
                raise DatabaseError(f"Snapshot failed: {exc}") from exc
            finally:
                dest.close()

    def table_columns(self, table: str) -> list[str]:
        """Return column names of ``table`` (used by tests and diagnostics)."""
        if not table.isidentifier():
            raise ValueError(f"Invalid table name: {table!r}")
        return [row["name"] for row in self.query(f"PRAGMA table_info({table})")]
