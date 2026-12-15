"""Flash & Recovery page. **Planned: Phase 4.**"""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from app.ui.widgets import PlannedPage


def build_recovery_panel(parent: QWidget | None = None) -> QWidget:
    """Return the placeholder page describing planned recovery workflows."""
    return PlannedPage(
        "Flash & Recovery",
        4,
        "Manufacturer-supported update and recovery workflows with safety checks.",
        [
            "10-step safety sequence: identify, verify, validate, confirm, execute, verify result",
            "Explicit confirmation and data-loss warnings before any destructive step",
            "Dry-run simulation for supported operations",
            "Official account and screen-lock recovery guidance (no bypass of FRP or locks)",
            "Progress reporting, cancellation and full operation logs",
        ],
        parent,
    )
