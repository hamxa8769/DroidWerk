"""Export repair history (device sightings and operations) to CSV.

Exports contain the same data as the database: no serial numbers or other identifiers.
"""

from __future__ import annotations

import csv
from pathlib import Path

from app.database.repositories import DeviceRepository, OperationRepository


def export_history_csv(
    target: Path, devices: DeviceRepository, operations: OperationRepository, limit: int = 10_000
) -> tuple[int, int]:
    """Write one CSV with a ``record`` column (``device`` or ``operation``).

    Returns the number of device and operation rows written.
    """
    sightings = devices.recent(limit)
    ops = operations.recent(limit)
    with target.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "record",
                "id",
                "time_utc",
                "manufacturer_or_type",
                "model_or_status",
                "chipset",
                "android_version",
                "build_or_result",
                "mode_or_error",
            ]
        )
        for d in sightings:
            writer.writerow(
                [
                    "device",
                    d.id,
                    d.detected_at,
                    d.manufacturer or "",
                    d.model or "",
                    d.chipset or "",
                    d.android_version or "",
                    d.build_number or "",
                    d.connection_mode,
                ]
            )
        for o in ops:
            writer.writerow(
                [
                    "operation",
                    o.id,
                    o.started_at,
                    o.operation_type,
                    o.status.value,
                    "",
                    "",
                    o.result or "",
                    o.error_message or "",
                ]
            )
    return len(sightings), len(ops)
