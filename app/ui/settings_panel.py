"""Settings page: safety mode, USB polling, logging and storage locations."""

from __future__ import annotations

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.communication.platform_tools import PLATFORM_TOOLS_URL
from app.core.application import AppContext
from app.core.configuration import LOG_LEVELS
from app.database.database import DatabaseError
from app.ui.theme import PALETTE
from app.ui.widgets import PageHeader


class SettingsPanel(QWidget):
    """Edit and persist :class:`~app.core.configuration.Settings`."""

    settings_changed = Signal()
    tools_changed = Signal()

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
        self.dry_run.setToolTip(
            "When on, operations stop after confirmation and no device command is run. "
            "Firmware flashing plans are always dry-run only."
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

        tools_row = QHBoxLayout()
        tools_row.setSpacing(8)
        self.tools_dir = QLineEdit()
        self.tools_dir.setPlaceholderText("Auto-detect (PATH, ANDROID_HOME, Android Studio SDK)")
        self.tools_dir.setMinimumWidth(420)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse_tools)
        self.detect_button = QPushButton("Detect")
        self.detect_button.clicked.connect(self.detect_tools)
        tools_row.addWidget(self.tools_dir)
        tools_row.addWidget(browse)
        tools_row.addWidget(self.detect_button)
        form.addRow("Platform-tools folder", tools_row)
        self.tools_status = QLabel()
        self.tools_status.setObjectName("MonoValue")
        self.tools_status.setWordWrap(True)
        self.tools_status.setMinimumWidth(560)
        self.tools_status.setOpenExternalLinks(True)
        form.addRow("", self.tools_status)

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
        self.dry_run.setChecked(s.dry_run)
        self.auto_refresh.setChecked(s.auto_refresh)
        self.poll.setValue(max(1, s.usb_poll_interval_ms // 1000))
        self.log_level.setCurrentText(s.log_level)
        self.tools_dir.setText(s.platform_tools_dir)
        self._show_tools()

    def _confirm_live(self) -> bool:
        """Ask before turning dry-run off."""
        answer = QMessageBox.warning(
            self,
            "Turn off dry-run mode?",
            "Live mode runs real device commands (currently: reboot operations) after the "
            "safety checks and your confirmation. Firmware flashing stays dry-run only.\n\n"
            "Turn off dry-run mode?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _show_tools(self) -> None:
        tools = self._ctx.tools
        text = tools.summary()
        if not tools.available:
            text += (
                f"  <a style='color:{PALETTE['accent']}' href='{PLATFORM_TOOLS_URL}'>"
                "Download from developer.android.com</a>"
            )
        else:
            path = tools.adb.path if tools.adb else ""
            text += f"<br><span style='color:{PALETTE['text_dim']}'>{path}</span>"
        self.tools_status.setText(text)

    def _browse_tools(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose the platform-tools folder")
        if folder:
            self.tools_dir.setText(folder)
            self.detect_tools()

    def detect_tools(self) -> None:
        """Locate adb/fastboot using the folder in the field (persisted on Save)."""
        self._ctx.settings.platform_tools_dir = self.tools_dir.text().strip()
        self._ctx.reload_platform_tools()
        self._show_tools()
        self.tools_changed.emit()

    def save(self) -> None:
        """Validate, persist and announce the new settings."""
        s = self._ctx.settings
        if s.dry_run and not self.dry_run.isChecked() and not self._confirm_live():
            self.dry_run.setChecked(True)
        s.dry_run = self.dry_run.isChecked()
        s.auto_refresh = self.auto_refresh.isChecked()
        s.usb_poll_interval_ms = self.poll.value() * 1000
        s.log_level = self.log_level.currentText()
        tools_changed = s.platform_tools_dir != self.tools_dir.text().strip()
        s.platform_tools_dir = self.tools_dir.text().strip()
        try:
            s.save()
        except (DatabaseError, ValueError) as exc:
            self.status.setText(f"Not saved: {exc}")
            return
        self._ctx.apply_log_level()
        if tools_changed:
            self.detect_tools()
        self.status.setText("Saved.")
        self.settings_changed.emit()
