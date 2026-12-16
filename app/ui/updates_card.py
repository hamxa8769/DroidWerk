"""Settings card for in-app updates: check, read release notes, download, verify, restart."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app import __version__
from app.core.application import AppContext
from app.core.cancellation import CancelToken, ProgressCallback
from app.core.updater import CheckStatus, UpdateCheck, github_token, running_frozen
from app.ui.theme import PALETTE
from app.ui.widgets import Badge, caps_label
from app.ui.workers import BackgroundRunner, ProgressRunner


class UpdatesCard(QFrame):
    """Update controls. Emits ``update_available(version)`` when a newer release is found."""

    update_available = Signal(str)

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._check: UpdateCheck | None = None
        self._staged_exe: Path | None = None
        self.setObjectName("Card")
        self._checker = BackgroundRunner(self)
        self._checker.finished.connect(self._on_checked)
        self._checker.failed.connect(lambda m: self._set_status(f"Check failed: {m}", "danger"))
        self._downloader = ProgressRunner(self)
        self._downloader.progress.connect(self._on_progress)
        self._downloader.finished.connect(self._on_downloaded)
        self._downloader.failed.connect(self._on_download_failed)
        self._downloader.cancelled.connect(lambda: self._on_download_failed("Cancelled."))

        box = QVBoxLayout(self)
        box.setContentsMargins(20, 18, 20, 18)
        box.setSpacing(10)
        head = QHBoxLayout()
        head.addWidget(caps_label("Updates", "CardTitle"))
        head.addStretch(1)
        self.version_badge = Badge(f"INSTALLED · v{__version__}", "muted")
        head.addWidget(self.version_badge)
        box.addLayout(head)

        form = QFormLayout()
        form.setHorizontalSpacing(24)
        self.repo_edit = QLineEdit(ctx.settings.update_repository)
        self.repo_edit.setMinimumWidth(320)
        form.addRow("Release source (GitHub)", self.repo_edit)
        self.on_start = QCheckBox("Check for updates when DroidWerk starts")
        self.on_start.setChecked(ctx.settings.check_updates_on_start)
        form.addRow("", self.on_start)
        self.prerelease = QCheckBox("Include pre-release versions")
        self.prerelease.setChecked(ctx.settings.include_prereleases)
        form.addRow("", self.prerelease)
        token_state = "detected" if github_token() else "not set"
        token_note = QLabel(
            f"Private repository access: DROIDWERK_GITHUB_TOKEN environment variable "
            f"({token_state}). The token is read only for requests and is never stored."
        )
        token_note.setWordWrap(True)
        token_note.setObjectName("CardNote")
        form.addRow("", token_note)
        box.addLayout(form)

        row = QHBoxLayout()
        self.check_button = QPushButton("Check for updates")
        self.check_button.setProperty("primary", True)
        self.check_button.clicked.connect(self.check_now)
        self.download_button = QPushButton("Download and verify")
        self.download_button.clicked.connect(self.download)
        self.download_button.setVisible(False)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self._downloader.cancel)
        self.cancel_button.setVisible(False)
        self.restart_button = QPushButton("Restart into new version")
        self.restart_button.setProperty("primary", True)
        self.restart_button.clicked.connect(self.restart_into_update)
        self.restart_button.setVisible(False)
        for b in (self.check_button, self.download_button, self.cancel_button, self.restart_button):
            row.addWidget(b)
        row.addStretch(1)
        box.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        box.addWidget(self.progress)
        self.status = QLabel()
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        self.notes = QTextBrowser()
        self.notes.setOpenExternalLinks(True)
        self.notes.setMinimumHeight(160)
        self.notes.setVisible(False)
        box.addWidget(self.notes)
        if not running_frozen():
            dev = QLabel(
                "Running from source: updates can be checked here, but install them "
                "with git pull (installation is for the packaged app)."
            )
            dev.setWordWrap(True)
            dev.setObjectName("CardNote")
            box.addWidget(dev)

    # ------------------------------------------------------------------ settings
    def apply_to_settings(self) -> None:
        """Copy the card's values into settings (persisted by the Settings page)."""
        s = self._ctx.settings
        s.update_repository = self.repo_edit.text().strip()
        s.check_updates_on_start = self.on_start.isChecked()
        s.include_prereleases = self.prerelease.isChecked()

    # ------------------------------------------------------------------ check
    def check_now(self) -> bool:
        """Start a background update check."""
        self.apply_to_settings()
        updater = self._ctx.rebuild_updater()
        include = self._ctx.settings.include_prereleases
        started = self._checker.submit(lambda: updater.check(include))
        if started:
            self.check_button.setEnabled(False)
            self._set_status("Checking GitHub releases…", "muted")
        return started

    def show_check(self, check: UpdateCheck) -> None:
        """Display a check result (also used by the startup check)."""
        self._on_checked(check)

    def _on_checked(self, result: object) -> None:
        self.check_button.setEnabled(True)
        if not isinstance(result, UpdateCheck):
            return
        self._check = result
        if result.status is CheckStatus.ERROR:
            self._set_status(result.message, "danger")
            return
        release = result.release
        if result.status is CheckStatus.AVAILABLE and release is not None:
            pre = " (pre-release)" if release.prerelease else ""
            self._set_status(
                f"Version {release.version}{pre} is available "
                f"({release.asset_size / 1_048_576:.0f} MB).",
                "success",
            )
            self.notes.setMarkdown(
                f"## {release.name}\n\n{release.notes}\n\n[View on GitHub]({release.html_url})"
            )
            self.notes.setVisible(True)
            self.download_button.setVisible(running_frozen())
            self.update_available.emit(release.version)
        else:
            self._set_status(result.message, "muted")
            self.notes.setVisible(False)
            self.download_button.setVisible(False)

    # ------------------------------------------------------------------ download
    def download(self) -> bool:
        """Download, verify and stage the available release."""
        if self._check is None or self._check.release is None:
            return False
        release, updater = self._check.release, self._ctx.updater

        def work(progress: ProgressCallback, cancel: CancelToken) -> Path:
            return updater.download_and_verify(release, progress, cancel)

        started = self._downloader.submit(work)
        if started:
            self.progress.setValue(0)
            self.progress.setVisible(True)
            self.cancel_button.setVisible(True)
            self.download_button.setEnabled(False)
            self._set_status(f"Downloading {release.asset_name}…", "muted")
        return started

    def _on_progress(self, done: int, total: int) -> None:
        self.progress.setMaximum(max(total, 1))
        self.progress.setValue(done)

    def _on_downloaded(self, exe: object) -> None:
        self.progress.setVisible(False)
        self.cancel_button.setVisible(False)
        self.download_button.setEnabled(True)
        if isinstance(exe, Path):
            self._staged_exe = exe
            self.download_button.setVisible(False)
            self.restart_button.setVisible(True)
            self._set_status(
                "Update downloaded, SHA-256 verified and installed side by side. "
                "Restart to use it; this version stays available.",
                "success",
            )

    def _on_download_failed(self, message: str) -> None:
        self.progress.setVisible(False)
        self.cancel_button.setVisible(False)
        self.download_button.setEnabled(True)
        self._set_status(message, "danger")

    def restart_into_update(self) -> None:
        """Launch the staged version and quit this one."""
        if self._staged_exe is None:
            return
        self._ctx.updater.launch(self._staged_exe)
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _set_status(self, text: str, tone: str) -> None:
        color = {"success": PALETTE["success"], "danger": PALETTE["danger"]}.get(
            tone, PALETTE["text_muted"]
        )
        self.status.setText(f"<span style='color:{color}'>{text}</span>")
