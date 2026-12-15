"""Repair History page: device sightings and operation log from SQLite."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.application import AppContext
from app.core.history_export import export_history_csv
from app.database.database import DatabaseError
from app.ui.widgets import PageHeader, caps_label


def _table(headers: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return table


class HistoryPanel(QWidget):
    """Read-only view of the ``devices`` and ``operations`` tables."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(10)
        header = PageHeader(
            "Repair History",
            "Every Android-candidate connection is recorded without serial numbers.",
            eyebrow="Records",
        )
        reload_button = QPushButton("Reload")
        reload_button.clicked.connect(self.reload)
        export_button = QPushButton("Export CSV…")
        export_button.clicked.connect(self.export_csv)
        header.action_row.addWidget(export_button)
        header.action_row.addWidget(reload_button)
        layout.addWidget(header)

        layout.addWidget(caps_label("Device sightings"))
        self.devices = _table(["#", "DETECTED (UTC)", "MANUFACTURER", "CHIPSET", "MODE"])
        layout.addWidget(self.devices, 2)

        layout.addWidget(caps_label("Operations"))
        self.operations = _table(["#", "TYPE", "STATUS", "STARTED", "COMPLETED", "ERROR"])
        layout.addWidget(self.operations, 1)
        self.message = QLabel()
        self.message.setObjectName("PageSubtitle")
        layout.addWidget(self.message)
        self.reload()

    def export_csv(self, target: Path | None = None) -> Path | None:
        """Export history to CSV (asks for a file name when ``target`` is not given)."""
        if target is None:
            name, _ = QFileDialog.getSaveFileName(
                self, "Export repair history", "droidwerk-history.csv", "CSV files (*.csv)"
            )
            if not name:
                return None
            target = Path(name)
        try:
            n_dev, n_ops = export_history_csv(target, self._ctx.devices, self._ctx.operations)
        except (OSError, DatabaseError) as exc:
            self.message.setText(f"Export failed: {exc}")
            return None
        self.message.setText(f"Exported {n_dev} sightings and {n_ops} operations to {target}")
        return target

    def reload(self) -> None:
        """Re-read both tables from the database."""
        try:
            sightings = self._ctx.devices.recent(200)
            operations = self._ctx.operations.recent(200)
        except DatabaseError as exc:
            self.message.setText(f"Could not read history: {exc}")
            return
        self.devices.setRowCount(len(sightings))
        for row, s in enumerate(sightings):
            for col, value in enumerate(
                [
                    str(s.id),
                    s.detected_at.replace("T", " ")[:19],
                    s.manufacturer or "-",
                    s.chipset or "-",
                    s.connection_mode,
                ]
            ):
                self.devices.setItem(row, col, QTableWidgetItem(value))
        self.operations.setRowCount(len(operations))
        for row, o in enumerate(operations):
            for col, value in enumerate(
                [
                    str(o.id),
                    o.operation_type,
                    o.status.value,
                    o.started_at,
                    o.completed_at or "-",
                    o.error_message or "-",
                ]
            ):
                self.operations.setItem(row, col, QTableWidgetItem(value))
        self.message.setText("No device operations recorded yet." if not operations else "")
