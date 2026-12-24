"""Live Device page: screen mirror (scrcpy) and a live logcat viewer. All read-only."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QTextCharFormat
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.communication.logcat import LEVELS, LogcatReader, LogLine
from app.communication.scrcpy_manager import SCRCPY_URL, ScrcpyOptions
from app.core.android_service import AndroidIdentity
from app.core.application import AppContext
from app.ui.theme import PALETTE
from app.ui.widgets import Badge, PageHeader, caps_label

_LEVEL_COLORS = {
    "V": PALETTE["text_dim"],
    "D": PALETTE["text_muted"],
    "I": "#C9D4E0",
    "W": PALETTE["warning"],
    "E": PALETTE["danger"],
    "F": PALETTE["danger"],
}
_MAX_BUFFER = 5000


class _LogBridge(QObject):
    """Carries logcat lines from the reader thread to the UI thread."""

    line = Signal(object)
    exited = Signal(object)


class LivePanel(QWidget):
    """Screen mirror and live logcat for the active device."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._active: AndroidIdentity | None = None
        self._reader: LogcatReader | None = None
        self._buffer: list[LogLine] = []
        self._bridge = _LogBridge()
        self._bridge.line.connect(self._on_line)
        self._bridge.exited.connect(self._on_exit)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(12)
        header = PageHeader(
            "Live Device",
            "Mirror the screen and watch the live log. Both are read-only and use the ADB "
            "connection you have already authorised.",
            eyebrow="Live",
        )
        self.device_badge = Badge("NO DEVICE", "muted")
        header.action_row.addWidget(self.device_badge)
        layout.addWidget(header)

        layout.addWidget(self._build_mirror())
        layout.addWidget(self._build_logcat(), 1)
        self.set_active(None)

    # ------------------------------------------------------------------ mirror
    def _build_mirror(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        box = QVBoxLayout(card)
        box.setContentsMargins(18, 14, 18, 14)
        box.setSpacing(10)
        box.addWidget(caps_label("Screen mirror · scrcpy", "CardTitle"))
        row = QHBoxLayout()
        self.view_only = QCheckBox("View only")
        self.screen_off = QCheckBox("Turn device screen off")
        self.record = QCheckBox("Record to file")
        for box_widget in (self.view_only, self.screen_off, self.record):
            row.addWidget(box_widget)
        row.addStretch(1)
        self.mirror_button = QPushButton("Open screen mirror")
        self.mirror_button.setProperty("primary", True)
        self.mirror_button.clicked.connect(self.open_mirror)
        row.addWidget(self.mirror_button)
        box.addLayout(row)
        self.mirror_status = QLabel()
        self.mirror_status.setObjectName("PageSubtitle")
        self.mirror_status.setWordWrap(True)
        self.mirror_status.setOpenExternalLinks(True)
        box.addWidget(self.mirror_status)
        return card

    def open_mirror(self) -> None:
        """Launch scrcpy for the active device."""
        identity = self._active
        if identity is None or identity.source != "adb":
            self.mirror_status.setText("Connect a device over ADB to mirror it.")
            return
        record_path = None
        if self.record.isChecked():
            path, _ = QFileDialog.getSaveFileName(
                self, "Record screen to", "droidwerk-screen.mp4", "Video (*.mp4 *.mkv)"
            )
            if not path:
                return
            record_path = Path(path)
        options = ScrcpyOptions(
            view_only=self.view_only.isChecked(),
            turn_screen_off=self.screen_off.isChecked(),
            record_path=record_path,
        )
        try:
            self._ctx.scrcpy.launch(identity.serial, options)
        except (RuntimeError, OSError) as exc:
            self.mirror_status.setText(f"Could not open the mirror: {exc}")
            return
        self.mirror_status.setText("Screen mirror opened in a separate window.")

    # ------------------------------------------------------------------ logcat
    def _build_logcat(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        box = QVBoxLayout(card)
        box.setContentsMargins(18, 14, 18, 14)
        box.setSpacing(10)
        head = QHBoxLayout()
        head.addWidget(caps_label("Live log · logcat", "CardTitle"))
        head.addStretch(1)
        head.addWidget(QLabel("Level"))
        self.level_combo = QComboBox()
        self.level_combo.addItems(list(LEVELS))
        self.level_combo.setCurrentText("I")
        self.level_combo.currentTextChanged.connect(self._refilter)
        head.addWidget(self.level_combo)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter by tag or text…")
        self.search.setMinimumWidth(200)
        self.search.textChanged.connect(self._refilter)
        head.addWidget(self.search)
        self.logcat_button = QPushButton("Start")
        self.logcat_button.setProperty("primary", True)
        self.logcat_button.clicked.connect(self.toggle_logcat)
        head.addWidget(self.logcat_button)
        self.save_button = QPushButton("Save…")
        self.save_button.clicked.connect(self.save_log)
        head.addWidget(self.save_button)
        box.addLayout(head)

        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("LogView")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(_MAX_BUFFER)
        self.log_view.setPlaceholderText("Press Start to stream the device log (read-only).")
        box.addWidget(self.log_view, 1)
        self.logcat_status = QLabel()
        self.logcat_status.setObjectName("PageSubtitle")
        box.addWidget(self.logcat_status)
        return card

    def toggle_logcat(self) -> None:
        """Start or stop the logcat stream."""
        if self._reader is not None and self._reader.running:
            self.stop_logcat()
            return
        identity = self._active
        if identity is None or identity.source != "adb" or identity.state != "device":
            self.logcat_status.setText("Connect a device over ADB (state: device) to read the log.")
            return
        adb = self._ctx.tools.adb
        if adb is None:
            self.logcat_status.setText("adb was not found. Install platform-tools in Settings.")
            return
        self._buffer.clear()
        self.log_view.clear()
        self._reader = LogcatReader(adb.path, identity.serial)
        self._reader.start(self._bridge.line.emit, self._bridge.exited.emit)
        self.logcat_button.setText("Stop")
        self.logcat_status.setText("Streaming…")

    def stop_logcat(self) -> None:
        """Stop the stream if it is running."""
        if self._reader is not None:
            self._reader.stop()
        self.logcat_button.setText("Start")
        self.logcat_status.setText("Stopped.")

    def _on_line(self, line: object) -> None:
        if not isinstance(line, LogLine):
            return
        self._buffer.append(line)
        if len(self._buffer) > _MAX_BUFFER:
            self._buffer = self._buffer[-_MAX_BUFFER:]
        if line.matches(self.level_combo.currentText(), self.search.text().strip()):
            self._append(line)

    def _on_exit(self, error: object) -> None:
        self.logcat_button.setText("Start")
        self.logcat_status.setText(f"Log stream ended: {error}" if error else "Log stream ended.")

    def _append(self, line: LogLine) -> None:
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(_LEVEL_COLORS.get(line.level, "#C9D4E0")))
        cursor = self.log_view.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(line.raw + "\n", fmt)
        self.log_view.setTextCursor(cursor)
        self.log_view.ensureCursorVisible()

    def _refilter(self) -> None:
        min_level, text = self.level_combo.currentText(), self.search.text().strip()
        self.log_view.clear()
        for line in self._buffer:
            if line.matches(min_level, text):
                self._append(line)

    def save_log(self) -> None:
        """Save the currently shown log to a text file."""
        if not self.log_view.toPlainText():
            self.logcat_status.setText("Nothing to save yet.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save log", "droidwerk-logcat.txt", "Text (*.txt)"
        )
        if path:
            Path(path).write_text(self.log_view.toPlainText(), encoding="utf-8")
            self.logcat_status.setText(f"Saved to {path}.")

    # ------------------------------------------------------------------ active device
    def set_active(self, identity: AndroidIdentity | None) -> None:
        """Follow the active device; stop any stream from a previous device."""
        changed = identity is not self._active
        if changed and self._reader is not None and self._reader.running:
            self.stop_logcat()
        self._active = identity
        scrcpy_ok = self._ctx.scrcpy.available
        is_adb = identity is not None and identity.source == "adb"
        if identity is None:
            self.device_badge.update_badge("NO DEVICE", "muted")
        else:
            self.device_badge.update_badge(
                f"{identity.display_name} · {identity.source}/{identity.state}".upper(),
                "info" if is_adb else "muted",
            )
        self.mirror_button.setEnabled(scrcpy_ok and is_adb)
        if not scrcpy_ok:
            link = f"<a style='color:{PALETTE['accent']}' href='{SCRCPY_URL}'>scrcpy</a>"
            self.mirror_status.setText(
                f"scrcpy was not found. Install {link} (github.com/Genymobile/scrcpy) "
                "and add it to PATH."
            )
        elif not is_adb:
            self.mirror_status.setText("Connect a device over ADB to mirror it.")
        else:
            self.mirror_status.setText("Ready.")
        self.logcat_button.setEnabled(
            is_adb and identity is not None and identity.state == "device"
        )
