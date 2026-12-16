"""Settings page: safety mode, USB polling, logging and storage locations."""

from __future__ import annotations

from pathlib import Path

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
    QListWidget,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.communication.platform_tools import PLATFORM_TOOLS_URL
from app.core.application import AppContext
from app.core.backup_manager import BackupError
from app.core.cancellation import CancelToken, ProgressCallback
from app.core.configuration import LOG_LEVELS
from app.database.database import DatabaseError
from app.ui.theme import PALETTE
from app.ui.updates_card import UpdatesCard
from app.ui.widgets import PageHeader, caps_label
from app.ui.workers import ProgressRunner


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
        self.install_button = QPushButton("Download official tools")
        self.install_button.setToolTip(
            "Download Google's Android SDK Platform-Tools and install them into the DroidWerk "
            "data folder (verified by Google's published SHA-1)."
        )
        self.install_button.clicked.connect(self.install_tools)
        tools_row.addWidget(self.tools_dir)
        tools_row.addWidget(browse)
        tools_row.addWidget(self.detect_button)
        tools_row.addWidget(self.install_button)
        form.addRow("Platform-tools folder", tools_row)
        self.tools_status = QLabel()
        self.tools_status.setObjectName("MonoValue")
        self.tools_status.setWordWrap(True)
        self.tools_status.setMinimumWidth(560)
        self.tools_status.setOpenExternalLinks(True)
        form.addRow("", self.tools_status)
        self.install_progress = QProgressBar()
        self.install_progress.setVisible(False)
        form.addRow("", self.install_progress)
        self._tools_runner = ProgressRunner(self)
        self._tools_runner.progress.connect(self._on_install_progress)
        self._tools_runner.finished.connect(self._on_install_finished)
        self._tools_runner.failed.connect(self._on_install_failed)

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
        self.updates = UpdatesCard(ctx)
        layout.addWidget(self.updates)
        layout.addWidget(self._build_backups())
        layout.addStretch(1)
        self.load()
        self.refresh_backups()

    def load(self) -> None:
        """Copy current settings into the form."""
        s = self._ctx.settings
        self.dry_run.setChecked(s.dry_run)
        self.auto_refresh.setChecked(s.auto_refresh)
        self.poll.setValue(max(1, s.usb_poll_interval_ms // 1000))
        self.log_level.setCurrentText(s.log_level)
        self.tools_dir.setText(s.platform_tools_dir)
        self._show_tools()

    # ------------------------------------------------------------------ backups
    def _build_backups(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        box = QVBoxLayout(card)
        box.setContentsMargins(20, 18, 20, 18)
        box.setSpacing(10)
        box.addWidget(caps_label("Workspace backups", "CardTitle"))
        intro = QLabel(
            "Backs up DroidWerk's database, history and reports (not firmware files). Restores "
            "are verified and applied on the next start."
        )
        intro.setWordWrap(True)
        intro.setObjectName("PageSubtitle")
        box.addWidget(intro)
        self.backup_list = QListWidget()
        self.backup_list.setObjectName("Plain")
        self.backup_list.setMaximumHeight(150)
        box.addWidget(self.backup_list)
        row = QHBoxLayout()
        self.create_backup_button = QPushButton("Create backup")
        self.create_backup_button.setProperty("primary", True)
        self.create_backup_button.clicked.connect(self.create_backup)
        self.verify_backup_button = QPushButton("Verify")
        self.verify_backup_button.clicked.connect(self.verify_backup)
        self.restore_backup_button = QPushButton("Restore on next start…")
        self.restore_backup_button.clicked.connect(self.schedule_restore)
        self.delete_backup_button = QPushButton("Delete…")
        self.delete_backup_button.clicked.connect(self.delete_backup)
        for b in (
            self.create_backup_button,
            self.verify_backup_button,
            self.restore_backup_button,
            self.delete_backup_button,
        ):
            row.addWidget(b)
        row.addStretch(1)
        box.addLayout(row)
        self.backup_status = QLabel()
        self.backup_status.setWordWrap(True)
        self.backup_status.setObjectName("PageSubtitle")
        box.addWidget(self.backup_status)
        phone = QLabel(
            "Phone data: use the official backup for your device (Google One backup in Android "
            "Settings, Samsung Smart Switch, or your manufacturer's backup app) before any repair."
        )
        phone.setWordWrap(True)
        phone.setObjectName("CardNote")
        box.addWidget(phone)
        return card

    def refresh_backups(self) -> None:
        """Re-list backups and the pending-restore state."""
        manager = self._ctx.backup_manager
        self._backups = manager.backups()
        self.backup_list.clear()
        for info in self._backups:
            self.backup_list.addItem(
                f"{info.created_at.replace('T', ' ')}  ·  v{info.app_version}  ·  "
                f"{info.files} files  ·  {info.size / 1024:.0f} KB  ·  {info.path.name}"
            )
        pending = manager.pending_restore()
        if pending is not None:
            self.backup_status.setText(f"Restore scheduled for next start: {pending.name}")

    def _selected_backup(self) -> Path | None:
        row = self.backup_list.currentRow()
        return self._backups[row].path if 0 <= row < len(self._backups) else None

    def create_backup(self) -> None:
        """Create a workspace backup now."""
        try:
            info = self._ctx.backup_manager.create(self._ctx.database)
        except BackupError as exc:
            self.backup_status.setText(str(exc))
            return
        self.refresh_backups()
        self.backup_status.setText(f"Backup created: {info.path.name}")

    def verify_backup(self) -> None:
        """Check the selected backup against its manifest."""
        path = self._selected_backup()
        if path is None:
            self.backup_status.setText("Select a backup first.")
            return
        try:
            problems = self._ctx.backup_manager.verify(path)
        except BackupError as exc:
            problems = [str(exc)]
        self.backup_status.setText(
            "Backup verified: all checksums match."
            if not problems
            else "Problems: " + "; ".join(problems)
        )

    def schedule_restore(self) -> None:
        """Schedule the selected backup to be restored on the next start."""
        path = self._selected_backup()
        if path is None:
            self.backup_status.setText("Select a backup first.")
            return
        answer = QMessageBox.question(
            self,
            "Restore workspace",
            f"Restore {path.name} the next time DroidWerk starts?\n\nThe current database is "
            "kept as droidwerk.db.pre-restore.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self._ctx.backup_manager.schedule_restore(path)
        except BackupError as exc:
            self.backup_status.setText(str(exc))
            return
        self.refresh_backups()

    def delete_backup(self) -> None:
        """Permanently delete the selected backup after confirmation."""
        path = self._selected_backup()
        if path is None:
            self.backup_status.setText("Select a backup first.")
            return
        answer = QMessageBox.warning(
            self,
            "Delete backup",
            f"Permanently delete {path.name}? This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._ctx.backup_manager.delete(path)
            self.refresh_backups()
            self.backup_status.setText(f"Deleted {path.name}.")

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

    def install_tools(self) -> None:
        """Download and install Google's platform-tools after confirmation."""
        if self._tools_runner.busy:
            return
        answer = QMessageBox.question(
            self,
            "Download platform-tools",
            "Download the official Android SDK Platform-Tools from Google "
            "(dl.google.com) and install them into the DroidWerk data folder?\n\n"
            "The download is verified against Google's published checksum. No system "
            "setting is changed and nothing is added to PATH.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        install = self._ctx.install_platform_tools

        def work(progress: ProgressCallback, cancel: CancelToken) -> object:
            install(progress, cancel)
            return None

        if self._tools_runner.submit(work):
            self.install_button.setEnabled(False)
            self.detect_button.setEnabled(False)
            self.install_progress.setRange(0, 0)  # busy until the first progress tick
            self.install_progress.setVisible(True)
            self.tools_status.setText("Downloading platform-tools from dl.google.com…")

    def _on_install_progress(self, done: int, total: int) -> None:
        self.install_progress.setRange(0, max(total, 1))
        self.install_progress.setValue(done)

    def _on_install_finished(self, _result: object) -> None:
        self.install_progress.setVisible(False)
        self.install_button.setEnabled(True)
        self.detect_button.setEnabled(True)
        self.tools_dir.setText(self._ctx.settings.platform_tools_dir)
        self._show_tools()
        self.tools_changed.emit()

    def _on_install_failed(self, message: str) -> None:
        self.install_progress.setVisible(False)
        self.install_button.setEnabled(True)
        self.detect_button.setEnabled(True)
        self._show_tools()
        self.tools_status.setText(f"Install failed: {message}")

    def save(self) -> None:
        """Validate, persist and announce the new settings."""
        s = self._ctx.settings
        if s.dry_run and not self.dry_run.isChecked() and not self._confirm_live():
            self.dry_run.setChecked(True)
        s.dry_run = self.dry_run.isChecked()
        s.auto_refresh = self.auto_refresh.isChecked()
        s.usb_poll_interval_ms = self.poll.value() * 1000
        s.log_level = self.log_level.currentText()
        self.updates.apply_to_settings()
        tools_changed = s.platform_tools_dir != self.tools_dir.text().strip()
        s.platform_tools_dir = self.tools_dir.text().strip()
        try:
            s.save()
        except (DatabaseError, ValueError) as exc:
            self.status.setText(f"Not saved: {exc}")
            return
        self._ctx.apply_log_level()
        self._ctx.rebuild_updater()
        if tools_changed:
            self.detect_tools()
        self.status.setText("Saved.")
        self.settings_changed.emit()
