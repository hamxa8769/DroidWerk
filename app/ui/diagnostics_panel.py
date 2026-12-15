"""Diagnostics page. **Planned: Phase 4.**"""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from app.ui.widgets import PlannedPage


def build_diagnostics_panel(parent: QWidget | None = None) -> QWidget:
    """Return the placeholder page describing planned diagnostics."""
    return PlannedPage(
        "Diagnostics",
        4,
        "Software-fault diagnosis and read-only device reports.",
        [
            "Bootloop, recovery-mode and fastboot-mode diagnosis",
            "ADB connection and update-failure diagnosis",
            "Read-only modem / baseband status (identity is never altered)",
            "Software vs. possible hardware fault classification",
            "Exportable diagnostic reports",
        ],
        parent,
    )
