"""Automatic safety backup taken before a flash: a *restore point*.

A full partition backup needs root or an unlocked bootloader with special tooling, which
DroidWerk does not do. What it *can* do safely, read-only, before any flash is:

1. Record the device's exact current build (fingerprint, build id, bootloader, slot) to a JSON
   file, so you always know precisely which build to return to; and
2. For a Pixel, check whether the matching **factory image for that exact build** is already in
   the firmware library — the image you would flash to restore the device. DroidWerk can
   download it first (see the Pixel firmware feature) so a known-good restore image is on hand.

No serial or UDID is stored; the device is recorded only by its masked token and public build
identifiers.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.core.android_service import AndroidIdentity
from app.core.logging_config import get_logger
from app.database.models import FirmwareRecord

log = get_logger("restore-point")


@dataclass(frozen=True)
class RestorePoint:
    """A read-only record of the build a device was on before a flash."""

    created_at: str
    device: str  # masked token, never the real serial
    manufacturer: str | None
    model: str | None
    codename: str | None
    android_version: str | None
    build_id: str | None
    build_display: str | None
    bootloader_version: str | None
    current_slot: str | None
    verified_boot_state: str | None

    def summary(self) -> str:
        """One-line human summary."""
        build = self.build_display or self.build_id or "unknown build"
        model = self.model or self.codename or "device"
        return f"{model} · {build}" + (f" · slot {self.current_slot}" if self.current_slot else "")


def restore_point_from_identity(identity: AndroidIdentity) -> RestorePoint:
    """Capture the current build of ``identity`` as a :class:`RestorePoint` (no serial kept)."""
    return RestorePoint(
        created_at=datetime.now(tz=UTC).isoformat(timespec="seconds"),
        device=identity.masked_serial,
        manufacturer=identity.manufacturer or identity.brand,
        model=identity.model,
        codename=identity.codename,
        android_version=identity.android_version,
        build_id=identity.build_id,
        build_display=identity.build_display,
        bootloader_version=identity.bootloader_version,
        current_slot=identity.current_slot,
        verified_boot_state=identity.verified_boot_state,
    )


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-") or "device"


class RestorePointManager:
    """Save and list restore points, and find a matching restore image in the library.

    Args:
        directory: Where restore-point JSON files are written.
    """

    def __init__(self, directory: Path) -> None:
        self._dir = directory

    def capture(self, identity: AndroidIdentity) -> tuple[RestorePoint, Path]:
        """Record ``identity``'s current build to a JSON file. Returns the point and its path."""
        point = restore_point_from_identity(identity)
        self._dir.mkdir(parents=True, exist_ok=True)
        stamp = point.created_at.replace(":", "").replace("-", "")
        path = self._dir / f"{stamp}-{_slug(point.codename or point.model or 'device')}.json"
        path.write_text(json.dumps(asdict(point), indent=2), encoding="utf-8")
        log.info(
            "Restore point captured",
            extra={"ctx": {"codename": point.codename, "build": point.build_id}},
        )
        return point, path

    def recent(self, limit: int = 20) -> list[RestorePoint]:
        """The most recent restore points, newest first."""
        if not self._dir.is_dir():
            return []
        points: list[RestorePoint] = []
        for file in sorted(self._dir.glob("*.json"), reverse=True)[:limit]:
            try:
                points.append(RestorePoint(**json.loads(file.read_text(encoding="utf-8"))))
            except (OSError, ValueError, TypeError):
                continue
        return points

    @staticmethod
    def restore_image_in_library(
        identity: AndroidIdentity, records: list[FirmwareRecord]
    ) -> FirmwareRecord | None:
        """The library package matching the device's current build, if present (the restore image).

        Matches a factory/OTA whose version or path carries the device's current build id.
        """
        build = (identity.build_id or "").lower()
        codename = (identity.codename or "").lower()
        if not build or not codename:
            return None
        for record in records:
            haystack = f"{record.version} {record.package_path}".lower()
            if build in haystack and codename in haystack:
                return record
        return None
