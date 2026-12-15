"""Settings page: safety mode, USB polling, logging and storage locations."""

from __future__ import annotations

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.core.application import AppContext
from app.core.configuration import LOG_LEVELS
from app.database.database import DatabaseError
from app.ui.widgets import PageHeader


class SettingsPanel(QWidget):
    """Edit and persist :class:`~app.core.configuration.Settings`."""

    settings_changed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(14)
        layout.addWidget(
            PageHeader(
                "Settings", "Preferences are stored in the local database.", eyebrow="Preferences"
            )
        )

        card = QFrame()
        card.setObjectName("Card")
        form = QFormLayout(card)
        form.setContentsMargins(20, 18, 20, 18)
        form.setVerticalSpacing(14)
        form.setHorizontalSpacing(24)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)

        self.dry_run = QCheckBox("Dry-run mode (simulate device operations)")
        self.dry_run.setChecked(True)
        self.dry_run.setEnabled(False)
        self.dry_run.setToolTip(
            "Locked on in v0.1: there are no real device operations to run yet."
        )
        form.addRow("Safety", self.dry_run)

        self.auto_refresh = QCheckBox("Refresh the USB device list automatically")
        form.addRow("USB", self.auto_refresh)

        self.poll = QSpinBox()
        self.poll.setRange(1, 60)
        self.poll.setSuffix(" s")
        self.poll.setMinimumWidth(140)
        form.addRow("Refresh interval", self.poll)

        self.log_level = QComboBox()
        self.log_level.addItems(list(LOG_LEVELS))
        self.log_level.setMinimumWidth(140)
        form.addRow("Log level", self.log_level)

        paths = ctx.paths
        for label, value in (
            ("Data folder", paths.data_dir),
            ("Database", paths.database_file),
            ("Logs", paths.logs_dir),
        ):
            path_label = QLabel(str(value))
            path_label.setObjectName("CardNote")
            form.addRow(label, path_label)
        layout.addWidget(card)

        buttons = QHBoxLayout()
        open_logs = QPushButton("Open logs folder")
        open_logs.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.logs_dir)))
        )
        self.save_button = QPushButton("Save settings")
        self.save_button.setProperty("primary", True)
        self.save_button.clicked.connect(self.save)
        self.status = QLabel()
        self.status.setObjectName("PageSubtitle")
        buttons.addWidget(open_logs)
        buttons.addStretch(1)
        buttons.addWidget(self.status)
        buttons.addWidget(self.save_button)
        layout.addLayout(buttons)
        layout.addStretch(1)
        self.load()

    def load(self) -> None:
        """Copy current settings into the form."""
        s = self._ctx.settings
        self.auto_refresh.setChecked(s.auto_refresh)
        self.poll.setValue(max(1, s.usb_poll_interval_ms // 1000))
        self.log_level.setCurrentText(s.log_level)

    def save(self) -> None:
        """Validate, persist and announce the new settings."""
        s = self._ctx.settings
        s.auto_refresh = self.auto_refresh.isChecked()
        s.usb_poll_interval_ms = self.poll.value() * 1000
        s.log_level = self.log_level.currentText()
        try:
            s.save()
        except (DatabaseError, ValueError) as exc:
            self.status.setText(f"Not saved: {exc}")
            return
        self._ctx.apply_log_level()
        self.status.setText("Saved.")
        self.settings_changed.emit()
