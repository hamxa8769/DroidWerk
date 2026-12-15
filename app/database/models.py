"""Plain data records that mirror the SQLite tables."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum


def utc_now() -> str:
    """Current UTC time as an ISO-8601 string (the storage format for all timestamps)."""
    return datetime.now(tz=UTC).isoformat(timespec="seconds")


class OperationStatus(StrEnum):
    """Lifecycle states of a device operation."""

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class VerificationStatus(StrEnum):
    """Integrity verification state of a firmware package."""

    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    FAILED = "failed"


@dataclass(frozen=True)
class DeviceRecord:
    """A device sighting. Serial numbers are intentionally not stored."""

    id: int | None
    manufacturer: str | None
    model: str | None
    chipset: str | None
    android_version: str | None
    build_number: str | None
    connection_mode: str
    detected_at: str


@dataclass(frozen=True)
class FirmwareRecord:
    """An imported firmware package (populated from Phase 3)."""

    id: int | None
    manufacturer: str
    model: str
    version: str
    region: str | None
    package_path: str
    checksum: str | None
    source: str | None
    verification_status: VerificationStatus


@dataclass(frozen=True)
class OperationRecord:
    """One attempted operation and its verified outcome."""

    id: int | None
    device_id: int | None
    operation_type: str
    status: OperationStatus
    started_at: str
    completed_at: str | None
    result: str | None
    error_message: str | None


@dataclass(frozen=True)
class DiagnosticRecord:
    """A generated diagnostic report file."""

    id: int | None
    device_id: int | None
    diagnostic_type: str
    report_path: str
    created_at: str


@dataclass(frozen=True)
class PluginRecord:
    """Registry entry for a manufacturer or chipset plugin."""

    id: int | None
    plugin_name: str
    version: str
    enabled: bool
    status: str
