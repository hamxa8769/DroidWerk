"""Firmware Manager page. **Planned: Phase 3.**"""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from app.ui.widgets import PlannedPage


def build_firmware_panel(parent: QWidget | None = None) -> QWidget:
    """Return the placeholder page describing the planned firmware manager."""
    return PlannedPage(
        "Firmware Manager",
        3,
        "Import, organise and verify official firmware packages.",
        [
            "Import packages from trusted manufacturer or authorised sources",
            "Organise by manufacturer and model, detect version",
            "SHA-256 integrity verification",
            "Model compatibility checks that reject mismatched packages",
            "Downgrade and data-loss warnings",
        ],
        parent,
    )
