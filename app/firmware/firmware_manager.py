"""Firmware library: import, verify, organise and remove packages.

Import is a single streaming pass that copies the file into
``data/firmware/<manufacturer>/<model>/`` while hashing it, so a multi-GB package is read
only once. A package whose checksum does not match its reference is **rejected**: the
partial copy is deleted and nothing is recorded.

Verification status meanings:

* ``verified``: the SHA-256 (or Samsung's embedded MD5) matched a reference: a checksum
  the user pasted from the official download page, a ``.sha256`` sidecar file, or the
  ``.tar.md5`` trailer.
* ``unverified``: imported without any reference to compare against.
* ``failed``: a later re-check found the stored file no longer matches its recorded checksum.
"""

from __future__ import annotations

import hashlib
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from app.core.cancellation import CancelToken, OperationCancelledError, ProgressCallback
from app.core.logging_config import get_logger
from app.database.models import FirmwareRecord, VerificationStatus
from app.database.repositories import FirmwareRepository
from app.firmware.checksum import (
    CHUNK_SIZE,
    find_reference_sha256,
    normalize_sha256,
    sha256_file,
    verify_tar_md5,
)
from app.firmware.firmware_parser import FirmwareMetadata, PackageFormat, parse_package

log = get_logger("firmware")

_SAFE_SEGMENT = re.compile(r"[^A-Za-z0-9._-]+")


class FirmwareError(RuntimeError):
    """Raised for invalid imports (missing source, checksum mismatch, duplicate …)."""


def safe_segment(value: str | None, fallback: str = "unknown") -> str:
    """Turn a manufacturer or model into a safe single folder name."""
    cleaned = _SAFE_SEGMENT.sub("_", (value or "").strip()).strip("._")
    return cleaned[:64] or fallback


@dataclass(frozen=True)
class ImportRequest:
    """What the user supplied when importing."""

    path: Path
    source: str
    expected_sha256: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    version: str | None = None
    region: str | None = None


@dataclass(frozen=True)
class ImportResult:
    """Outcome of an import."""

    record: FirmwareRecord
    metadata: FirmwareMetadata
    sha256: str
    reference: str  # where the verification reference came from, or "none"
    messages: tuple[str, ...] = field(default_factory=tuple)


class FirmwareManager:
    """Service behind the Firmware Manager page."""

    def __init__(self, firmware_dir: Path, repository: FirmwareRepository) -> None:
        self._dir = firmware_dir
        self._repo = repository

    def inspect(self, path: Path) -> FirmwareMetadata:
        """Read package metadata without importing (fast, read-only)."""
        if not path.is_file():
            raise FirmwareError(f"Not a file: {path}")
        return parse_package(path)

    def library(self) -> list[FirmwareRecord]:
        """All imported packages."""
        return self._repo.all()

    def import_package(
        self,
        request: ImportRequest,
        progress: ProgressCallback | None = None,
        cancel: CancelToken | None = None,
    ) -> ImportResult:
        """Validate, copy, hash, verify and record a package.

        Raises:
            FirmwareError: missing source, bad checksum format, mismatch or duplicate.
            app.core.cancellation.OperationCancelledError: if cancelled (partial copy removed).
        """
        source = request.source.strip()
        if not source:
            raise FirmwareError(
                "State where the package came from (e.g. the manufacturer's download page)."
            )
        if not request.path.is_file():
            raise FirmwareError(f"Not a file: {request.path}")
        expected = normalize_sha256(request.expected_sha256) if request.expected_sha256 else None
        reference = "user" if expected else "none"
        if expected is None:
            expected = find_reference_sha256(request.path)
            reference = "sidecar file" if expected else "none"

        metadata = parse_package(request.path)
        manufacturer = request.manufacturer or metadata.manufacturer or "Unknown"
        model = request.model or metadata.primary_device or "unknown"
        version = request.version or metadata.version or request.path.stem
        target_dir = self._dir / safe_segment(manufacturer) / safe_segment(model)
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / request.path.name
        if target.exists():
            raise FirmwareError(f"A file named {target.name} is already in the library.")

        partial = target.with_name(target.name + ".part")
        try:
            digest = self._copy_and_hash(request.path, partial, progress, cancel)
        except (OperationCancelledError, OSError):
            partial.unlink(missing_ok=True)
            raise

        messages: list[str] = []
        status = VerificationStatus.UNVERIFIED
        if expected is not None:
            if digest != expected:
                partial.unlink(missing_ok=True)
                log.warning("Firmware checksum mismatch", extra={"ctx": {"file": target.name}})
                raise FirmwareError(
                    "SHA-256 does not match the reference: the download is corrupt or not the "
                    "official package. It was not imported."
                )
            status = VerificationStatus.VERIFIED
            messages.append(f"SHA-256 matches the reference ({reference}).")
        elif metadata.format is PackageFormat.SAMSUNG_ODIN and target.name.lower().endswith(".md5"):
            embedded = verify_tar_md5(partial, cancel=cancel)
            if embedded is False:
                partial.unlink(missing_ok=True)
                raise FirmwareError("The embedded MD5 does not match: the package is corrupt.")
            if embedded:
                status, reference = VerificationStatus.VERIFIED, "embedded MD5"
                messages.append("Embedded Odin MD5 verified (integrity, not authenticity).")
        if status is VerificationStatus.UNVERIFIED:
            messages.append(
                "No reference checksum: integrity is unverified. Paste the SHA-256 from the "
                "official download page to verify."
            )

        duplicate = self._repo.find_by_checksum(digest)
        if duplicate is not None:
            partial.unlink(missing_ok=True)
            raise FirmwareError(f"This package is already in the library (#{duplicate.id}).")

        partial.replace(target)
        record = FirmwareRecord(
            id=None,
            manufacturer=manufacturer,
            model=model,
            version=version,
            region=request.region,
            package_path=str(target),
            checksum=digest,
            source=source,
            verification_status=status,
        )
        record_id = self._repo.add(record)
        stored = self._repo.get(record_id)
        assert stored is not None
        log.info(
            "Firmware imported",
            extra={
                "ctx": {
                    "id": record_id,
                    "format": metadata.format.value,
                    "status": status.value,
                    "reference": reference,
                }
            },
        )
        return ImportResult(stored, metadata, digest, reference, tuple(messages))

    @staticmethod
    def _copy_and_hash(
        src: Path, dst: Path, progress: ProgressCallback | None, cancel: CancelToken | None
    ) -> str:
        total = src.stat().st_size
        hasher = hashlib.sha256()
        done = 0
        with src.open("rb") as reader, dst.open("wb") as writer:
            while True:
                if cancel is not None:
                    cancel.raise_if_cancelled()
                chunk = reader.read(CHUNK_SIZE)
                if not chunk:
                    break
                hasher.update(chunk)
                writer.write(chunk)
                done += len(chunk)
                if progress is not None:
                    progress(done, total)
        return hasher.hexdigest()

    def reverify(
        self,
        firmware_id: int,
        progress: ProgressCallback | None = None,
        cancel: CancelToken | None = None,
    ) -> VerificationStatus:
        """Re-hash a stored package and compare with its recorded checksum.

        A match keeps the current status (``unverified`` stays unverified: a self-recorded hash
        proves the file is unchanged, not that it is official). A mismatch or missing file
        marks it ``failed``.
        """
        record = self._repo.get(firmware_id)
        if record is None:
            raise FirmwareError(f"Firmware #{firmware_id} not found")
        path = Path(record.package_path)
        if not path.is_file() or record.checksum is None:
            self._repo.set_status(firmware_id, VerificationStatus.FAILED)
            return VerificationStatus.FAILED
        digest = sha256_file(path, progress=progress, cancel=cancel)
        if digest != record.checksum:
            self._repo.set_status(firmware_id, VerificationStatus.FAILED)
            log.warning("Stored firmware changed on disk", extra={"ctx": {"id": firmware_id}})
            return VerificationStatus.FAILED
        return record.verification_status

    def remove(self, firmware_id: int, delete_file: bool) -> None:
        """Remove a package from the library, optionally deleting the stored file.

        Only files inside the firmware folder are ever deleted.
        """
        record = self._repo.get(firmware_id)
        if record is None:
            raise FirmwareError(f"Firmware #{firmware_id} not found")
        if delete_file:
            path = Path(record.package_path).resolve()
            if self._dir.resolve() not in path.parents:
                raise FirmwareError("Refusing to delete a file outside the firmware library.")
            path.unlink(missing_ok=True)
            for parent in (path.parent, path.parent.parent):
                if parent != self._dir.resolve() and parent.is_dir() and not any(parent.iterdir()):
                    shutil.rmtree(parent, ignore_errors=True)
        self._repo.delete(firmware_id)
        log.info(
            "Firmware removed", extra={"ctx": {"id": firmware_id, "file_deleted": delete_file}}
        )
