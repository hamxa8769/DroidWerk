"""Workspace backup and restore for DroidWerk's own data.

A backup is a zip in ``data/backups/`` containing a consistent SQLite snapshot (made with
SQLite's online backup API), the diagnostic reports and a ``manifest.json`` with a SHA-256 for
every file. Firmware packages are referenced by the database but **not** copied, because they
can be several GB. They can be downloaded again from the official sources.

Restoring replaces the live database, so it is scheduled: the backup is verified, a marker
file is written, and the restore is applied on the next start, before the database opens.
The previous database is kept as ``droidwerk.db.pre-restore``.

Phone data backups are not handled here. Use the official tools: Google One backup, Samsung
Smart Switch and the other manufacturer backup apps.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app import __version__
from app.core.configuration import AppPaths
from app.core.logging_config import get_logger
from app.database.database import Database, DatabaseError

log = get_logger("backup")

MANIFEST = "manifest.json"
DB_ENTRY = "database/droidwerk.db"
RESTORE_MARKER = "restore-pending.json"
MAX_ENTRY_BYTES = 2 * 1024**3


class BackupError(RuntimeError):
    """Raised when a backup cannot be created, verified or restored."""


@dataclass(frozen=True)
class BackupInfo:
    """Summary of one backup archive."""

    path: Path
    created_at: str
    app_version: str
    files: int
    size: int


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class BackupManager:
    """Create, list, verify, delete and schedule restore of workspace backups."""

    def __init__(self, paths: AppPaths) -> None:
        self._paths = paths
        self.backups_dir = paths.data_dir / "backups"

    def create(self, database: Database | None = None) -> BackupInfo:
        """Write a new backup and return its summary.

        Args:
            database: The open database to snapshot. Defaults to reading the database file.
        """
        self.backups_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(tz=UTC).strftime("%Y%m%d-%H%M%S-%f")[:-3]
        target = self.backups_dir / f"droidwerk-backup-{stamp}.zip"
        snapshot = self.backups_dir / f".snapshot-{stamp}.db"
        try:
            self._snapshot(database, snapshot)
            entries: dict[str, str] = {}
            with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                data = snapshot.read_bytes()
                zf.writestr(DB_ENTRY, data)
                entries[DB_ENTRY] = _sha256(data)
                reports = self._paths.reports_dir
                if reports.is_dir():
                    for report in sorted(reports.iterdir()):
                        if report.is_file() and report.suffix in (".json", ".html"):
                            blob = report.read_bytes()
                            name = f"reports/{report.name}"
                            zf.writestr(name, blob)
                            entries[name] = _sha256(blob)
                manifest = {
                    "format": 1,
                    "app_version": __version__,
                    "created_at": datetime.now(tz=UTC).isoformat(timespec="seconds"),
                    "files": entries,
                    "note": "Firmware packages are not included; "
                    "re-download them from official sources.",
                }
                zf.writestr(MANIFEST, json.dumps(manifest, indent=2))
        except (OSError, sqlite3.Error, zipfile.BadZipFile, DatabaseError) as exc:
            target.unlink(missing_ok=True)
            raise BackupError(f"Backup failed: {exc}") from exc
        finally:
            snapshot.unlink(missing_ok=True)
        log.info("Backup created", extra={"ctx": {"file": target.name, "files": len(entries)}})
        return self.info(target)

    def _snapshot(self, database: Database | None, target: Path) -> None:
        if database is not None:
            database.backup_to(target)
            return
        if not self._paths.database_file.is_file():
            raise BackupError("No database to back up yet.")
        src = sqlite3.connect(self._paths.database_file)
        dest = sqlite3.connect(target)
        try:
            src.backup(dest)
        finally:
            src.close()
            dest.close()

    def info(self, archive: Path) -> BackupInfo:
        """Read the manifest summary (raises ``BackupError`` for a malformed archive)."""
        manifest = self._manifest(archive)
        files = manifest.get("files", {})
        return BackupInfo(
            archive,
            str(manifest.get("created_at", "?")),
            str(manifest.get("app_version", "?")),
            len(files) if isinstance(files, dict) else 0,
            archive.stat().st_size,
        )

    def _manifest(self, archive: Path) -> dict[str, Any]:
        try:
            with zipfile.ZipFile(archive) as zf:
                data: dict[str, Any] = json.loads(zf.read(MANIFEST))
                return data
        except (OSError, KeyError, zipfile.BadZipFile, json.JSONDecodeError) as exc:
            raise BackupError(f"Not a DroidWerk backup: {exc}") from exc

    def backups(self) -> list[BackupInfo]:
        """Valid backups, newest first (malformed archives are skipped)."""
        if not self.backups_dir.is_dir():
            return []
        found = []
        for archive in sorted(self.backups_dir.glob("droidwerk-backup-*.zip"), reverse=True):
            try:
                found.append(self.info(archive))
            except BackupError:
                continue
        return found

    def verify(self, archive: Path) -> list[str]:
        """Check every file against the manifest. Returns a list of problems (empty = OK)."""
        manifest = self._manifest(archive)
        files = manifest.get("files", {})
        problems: list[str] = []
        if not isinstance(files, dict) or DB_ENTRY not in files:
            return ["Manifest does not list the database."]
        with zipfile.ZipFile(archive) as zf:
            for name, digest in files.items():
                if name.startswith("/") or ".." in Path(name).parts:
                    problems.append(f"Unsafe path in archive: {name}")
                    continue
                try:
                    info = zf.getinfo(name)
                except KeyError:
                    problems.append(f"Missing file: {name}")
                    continue
                if info.file_size > MAX_ENTRY_BYTES:
                    problems.append(f"File too large: {name}")
                    continue
                if _sha256(zf.read(name)) != digest:
                    problems.append(f"Checksum mismatch: {name}")
        return problems

    def delete(self, archive: Path) -> None:
        """Delete a backup archive inside the backups folder."""
        archive = archive.resolve()
        if self.backups_dir.resolve() not in archive.parents:
            raise BackupError("Refusing to delete a file outside the backups folder.")
        archive.unlink(missing_ok=True)

    # ------------------------------------------------------------------ restore
    def schedule_restore(self, archive: Path) -> None:
        """Verify ``archive`` and mark it to be restored on the next start."""
        problems = self.verify(archive)
        if problems:
            raise BackupError("Backup failed verification: " + "; ".join(problems))
        marker = self._paths.data_dir / RESTORE_MARKER
        marker.write_text(json.dumps({"archive": str(archive.resolve())}), encoding="utf-8")
        log.info("Restore scheduled", extra={"ctx": {"file": archive.name}})

    def pending_restore(self) -> Path | None:
        """Archive scheduled for restore, if any."""
        marker = self._paths.data_dir / RESTORE_MARKER
        if not marker.is_file():
            return None
        try:
            return Path(json.loads(marker.read_text(encoding="utf-8"))["archive"])
        except (OSError, KeyError, json.JSONDecodeError):
            return None

    def cancel_restore(self) -> None:
        """Remove the restore marker."""
        (self._paths.data_dir / RESTORE_MARKER).unlink(missing_ok=True)

    def apply_pending_restore(self) -> str | None:
        """Apply a scheduled restore. Call before the database is opened.

        Returns a message when a restore was applied, ``None`` when nothing was pending.
        Raises ``BackupError`` if verification fails (the marker is removed and nothing is changed).
        """
        archive = self.pending_restore()
        if archive is None:
            return None
        self.cancel_restore()
        problems = self.verify(archive) if archive.is_file() else ["archive missing"]
        if problems:
            raise BackupError("Scheduled restore skipped: " + "; ".join(problems))
        db = self._paths.database_file
        db.parent.mkdir(parents=True, exist_ok=True)
        if db.exists():
            shutil.copy2(db, db.with_name(db.name + ".pre-restore"))
        for suffix in ("-wal", "-shm"):
            db.with_name(db.name + suffix).unlink(missing_ok=True)
        with zipfile.ZipFile(archive) as zf:
            db.write_bytes(zf.read(DB_ENTRY))
            self._paths.reports_dir.mkdir(parents=True, exist_ok=True)
            for name in zf.namelist():
                if name.startswith("reports/") and "/" not in name[8:] and name[8:]:
                    (self._paths.reports_dir / name[8:]).write_bytes(zf.read(name))
        log.info("Restore applied", extra={"ctx": {"file": archive.name}})
        return f"Restored workspace from {archive.name} (previous database kept as .pre-restore)."
