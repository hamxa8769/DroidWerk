"""Firmware Manager page: import, verify, check compatibility and remove packages."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.android_service import AndroidIdentity
from app.core.application import AppContext
from app.core.cancellation import CancelToken, ProgressCallback
from app.database.models import FirmwareRecord, VerificationStatus
from app.firmware.compatibility import CheckStatus, CompatibilityStatus, check_compatibility
from app.firmware.firmware_manager import FirmwareError, ImportRequest, ImportResult
from app.firmware.firmware_parser import FirmwareMetadata, PackageParseError, parse_package
from app.ui.theme import PALETTE
from app.ui.widgets import Badge, PageHeader, caps_label
from app.ui.workers import ProgressRunner

COLUMNS = ["MANUFACTURER", "MODEL / DEVICE", "VERSION", "REGION", "STATUS", "SOURCE", "SHA-256"]
_STATUS_TONE = {
    VerificationStatus.VERIFIED: PALETTE["success"],
    VerificationStatus.UNVERIFIED: PALETTE["warning"],
    VerificationStatus.FAILED: PALETTE["danger"],
}
_CHECK_ICON = {
    CheckStatus.PASS: ("✓", PALETTE["success"]),
    CheckStatus.FAIL: ("✕", PALETTE["danger"]),
    CheckStatus.WARN: ("▲", PALETTE["warning"]),
    CheckStatus.UNKNOWN: ("?", PALETTE["text_muted"]),
    CheckStatus.INFO: ("i", PALETTE["signal"]),
}


def describe_metadata(meta: FirmwareMetadata) -> str:
    """Readable multi-line metadata summary."""
    rows = [
        ("Format", meta.format.value.replace("_", " ")),
        ("Manufacturer", meta.manufacturer),
        ("Target device(s)", ", ".join(meta.devices) if meta.devices else None),
        ("Version", meta.version),
        ("Android", meta.android_version),
        ("Security patch", meta.security_patch),
        ("Component", meta.component),
        ("OTA type", meta.ota_type),
        ("User data", meta.data_impact.value),
    ]
    return "\n".join(f"{k}: {v}" for k, v in rows if v)


class ImportDialog(QDialog):
    """Collects the package, its source and an optional reference checksum."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Import firmware package")
        self.setMinimumWidth(620)
        self.metadata: FirmwareMetadata | None = None
        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setVerticalSpacing(10)

        file_row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("Choose a package (.zip, .tar, .tar.md5, .img …)")
        self.path_edit.textChanged.connect(self._inspect)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        file_row.addWidget(self.path_edit, 1)
        file_row.addWidget(browse)
        form.addRow("Package", file_row)

        self.source_edit = QLineEdit()
        self.source_edit.setPlaceholderText("e.g. developers.google.com/android/images")
        self.source_edit.textChanged.connect(self._update_ok)
        form.addRow("Source", self.source_edit)

        self.sha_edit = QLineEdit()
        self.sha_edit.setPlaceholderText("Optional: SHA-256 from the official download page")
        form.addRow("Reference SHA-256", self.sha_edit)

        self.manufacturer_edit = QLineEdit()
        self.model_edit = QLineEdit()
        self.version_edit = QLineEdit()
        self.region_edit = QLineEdit()
        for label, edit in (
            ("Manufacturer", self.manufacturer_edit),
            ("Model / device", self.model_edit),
            ("Version", self.version_edit),
            ("Region", self.region_edit),
        ):
            edit.setPlaceholderText("From package metadata, or enter manually")
            form.addRow(label, edit)
        layout.addLayout(form)

        self.meta_label = QLabel("No package selected.")
        self.meta_label.setObjectName("MonoValue")
        self.meta_label.setWordWrap(True)
        layout.addWidget(self.meta_label)

        self.trusted = QCheckBox(
            "I obtained this package from the manufacturer or an authorised source."
        )
        self.trusted.toggled.connect(self._update_ok)
        layout.addWidget(self.trusted)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Import")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._update_ok()

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose firmware package")
        if path:
            self.path_edit.setText(path)

    def _inspect(self) -> None:
        path = Path(self.path_edit.text().strip())
        self.metadata = None
        if not path.is_file():
            self.meta_label.setText("No package selected.")
        else:
            try:
                self.metadata = parse_package(path)
            except (PackageParseError, OSError) as exc:
                self.meta_label.setText(f"Cannot read package: {exc}")
            else:
                self.meta_label.setText(describe_metadata(self.metadata))
                if not self.manufacturer_edit.text() and self.metadata.manufacturer:
                    self.manufacturer_edit.setText(self.metadata.manufacturer)
                if not self.model_edit.text() and self.metadata.primary_device:
                    self.model_edit.setText(self.metadata.primary_device)
                if not self.version_edit.text() and self.metadata.version:
                    self.version_edit.setText(self.metadata.version)
        self._update_ok()

    def _update_ok(self) -> None:
        ok = (
            self.metadata is not None
            and bool(self.source_edit.text().strip())
            and self.trusted.isChecked()
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(ok)

    def request(self) -> ImportRequest:
        """The import request built from the form."""
        return ImportRequest(
            path=Path(self.path_edit.text().strip()),
            source=self.source_edit.text().strip(),
            expected_sha256=self.sha_edit.text().strip() or None,
            manufacturer=self.manufacturer_edit.text().strip() or None,
            model=self.model_edit.text().strip() or None,
            version=self.version_edit.text().strip() or None,
            region=self.region_edit.text().strip() or None,
        )


class FirmwarePanel(QWidget):
    """Firmware library with background import/verify and compatibility checks."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._identities: list[AndroidIdentity] = []
        self._records: list[FirmwareRecord] = []
        self._runner = ProgressRunner(self)
        self._runner.progress.connect(self._on_progress)
        self._runner.cancelled.connect(lambda: self._finish_task("Cancelled.", "muted"))
        self._runner.failed.connect(lambda msg: self._finish_task(msg, "danger"))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(12)
        header = PageHeader(
            "Firmware Manager",
            "Official packages only. Every import is hashed; packages that fail their reference "
            "checksum are rejected. Nothing is ever flashed from this page.",
            eyebrow="Library",
        )
        self.count_badge = Badge("0 PACKAGES", "muted")
        self.import_button = QPushButton("Import package…")
        self.import_button.setProperty("primary", True)
        self.import_button.clicked.connect(self.open_import)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search manufacturer, model, version…")
        self.search.setMinimumWidth(240)
        self.search.textChanged.connect(self.reload)
        header.action_row.addWidget(self.search)
        header.action_row.addWidget(self.count_badge)
        header.action_row.addWidget(self.import_button)
        layout.addWidget(header)

        task_row = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setTextVisible(True)
        self.progress.setVisible(False)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setVisible(False)
        self.cancel_button.clicked.connect(self._runner.cancel)
        self.task_label = QLabel()
        self.task_label.setObjectName("PageSubtitle")
        self.task_label.setWordWrap(True)
        task_row.addWidget(self.progress, 1)
        task_row.addWidget(self.cancel_button)
        layout.addLayout(task_row)
        layout.addWidget(self.task_label)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._show_selected)
        self.table.setMinimumHeight(180)
        layout.addWidget(self.table, 2)

        actions = QHBoxLayout()
        self.verify_button = QPushButton("Re-verify")
        self.verify_button.clicked.connect(self.reverify_selected)
        self.remove_button = QPushButton("Remove…")
        self.remove_button.clicked.connect(self.remove_selected)
        actions.addWidget(caps_label("Selected package"))
        actions.addStretch(1)
        actions.addWidget(self.verify_button)
        actions.addWidget(self.remove_button)
        layout.addLayout(actions)

        details = QFrame()
        details.setObjectName("Card")
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(18, 14, 18, 14)
        details_layout.addWidget(caps_label("Compatibility with connected device", "CardTitle"))
        self.compat_badge = Badge("SELECT A PACKAGE", "muted")
        details_layout.addWidget(self.compat_badge, 0, Qt.AlignmentFlag.AlignLeft)
        self.compat_text = QLabel("Select a package to compare it with the connected device.")
        self.compat_text.setWordWrap(True)
        self.compat_text.setTextFormat(Qt.TextFormat.RichText)
        details_layout.addWidget(self.compat_text)
        layout.addWidget(details, 1)

        self.reload()

    # ---------------------------------------------------------------- data
    def set_identities(self, identities: tuple[AndroidIdentity, ...]) -> None:
        """Update the device used for compatibility checks."""
        changed = [i.serial for i in identities] != [i.serial for i in self._identities]
        self._identities = list(identities)
        if changed:
            self._show_selected()

    def reload(self) -> None:
        """Re-read the library from the database."""
        records = self._ctx.firmware_manager.library()
        query = self.search.text().strip().lower() if hasattr(self, "search") else ""
        if query:

            def haystack(r: FirmwareRecord) -> str:
                fields = (r.manufacturer, r.model, r.version, r.region or "", r.source or "")
                return " ".join(fields).lower()

            records = [r for r in records if query in haystack(r)]
        self._records = records
        self.table.setRowCount(len(self._records))
        for row, rec in enumerate(self._records):
            values = [
                rec.manufacturer,
                rec.model,
                rec.version,
                rec.region or "—",
                rec.verification_status.value,
                rec.source or "—",
                (rec.checksum or "")[:16] + "…",
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == 4:
                    item.setForeground(QColor(_STATUS_TONE[rec.verification_status]))
                if col == 6:
                    item.setToolTip(rec.checksum or "")
                self.table.setItem(row, col, item)
        n = len(self._records)
        self.count_badge.update_badge(
            f"{n} PACKAGE{'S' if n != 1 else ''}", "info" if n else "muted"
        )
        self._update_buttons()

    def selected_record(self) -> FirmwareRecord | None:
        """The highlighted package, if any."""
        rows = self.table.selectionModel().selectedRows()
        if rows and rows[0].row() < len(self._records):
            return self._records[rows[0].row()]
        return None

    def _update_buttons(self) -> None:
        has = self.selected_record() is not None and not self._runner.busy
        self.verify_button.setEnabled(has)
        self.remove_button.setEnabled(has)
        self.import_button.setEnabled(not self._runner.busy)

    # ---------------------------------------------------------------- compatibility
    def _show_selected(self) -> None:
        self._update_buttons()
        record = self.selected_record()
        if record is None:
            self.compat_badge.update_badge("SELECT A PACKAGE", "muted")
            self.compat_text.setText("Select a package to compare it with the connected device.")
            return
        path = Path(record.package_path)
        try:
            metadata = parse_package(path)
        except (PackageParseError, OSError) as exc:
            self.compat_badge.update_badge("FILE PROBLEM", "danger")
            self.compat_text.setText(f"Cannot read stored package: {exc}")
            return
        identity = next((i for i in self._identities if i.codename), None)
        report = check_compatibility(metadata, identity)
        tone = {
            CompatibilityStatus.COMPATIBLE: "success",
            CompatibilityStatus.INCOMPATIBLE: "danger",
            CompatibilityStatus.UNKNOWN: "warning",
        }[report.status]
        self.compat_badge.update_badge(report.summary.upper(), tone)
        lines = []
        for check in report.checks:
            icon, color = _CHECK_ICON[check.status]
            lines.append(
                f"<span style='color:{color}'><b>{icon}</b></span>&nbsp; "
                f"<b>{check.name}</b>: {check.detail}"
            )
        for warning in report.warnings:
            lines.append(f"<span style='color:{PALETTE['warning']}'>⚠</span>&nbsp; {warning}")
        lines.append(
            f"<span style='color:{PALETTE['text_dim']}'>{describe_metadata(metadata)}".replace(
                "\n", " · "
            )
            + "</span>"
        )
        self.compat_text.setText("<br>".join(lines))

    # ---------------------------------------------------------------- tasks
    def _start_task(self, label: str) -> None:
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.cancel_button.setVisible(True)
        self.task_label.setText(label)
        self._update_buttons()

    def _finish_task(self, message: str, tone: str) -> None:
        self.progress.setVisible(False)
        self.cancel_button.setVisible(False)
        color = {"danger": PALETTE["danger"], "success": PALETTE["success"]}.get(
            tone, PALETTE["text_muted"]
        )
        self.task_label.setText(f"<span style='color:{color}'>{message}</span>")
        self.reload()

    def _on_progress(self, done: int, total: int) -> None:
        self.progress.setMaximum(max(total, 1))
        self.progress.setValue(done)

    def open_import(self) -> None:
        """Show the import dialog and start the import in the background."""
        dialog = ImportDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.start_import(dialog.request())

    def start_import(self, request: ImportRequest) -> bool:
        """Import ``request`` on a worker thread."""
        manager = self._ctx.firmware_manager

        def work(progress: ProgressCallback, cancel: CancelToken) -> object:
            return manager.import_package(request, progress, cancel)

        def done(result: object) -> None:
            self._runner.finished.disconnect(done)
            if isinstance(result, ImportResult):
                tone = (
                    "success"
                    if result.record.verification_status is VerificationStatus.VERIFIED
                    else "warning"
                )
                self._finish_task(
                    f"Imported #{result.record.id}. " + " ".join(result.messages), tone
                )

        self._runner.finished.connect(done)
        started = self._runner.submit(work)
        if started:
            self._start_task(f"Importing {request.path.name} (copy + SHA-256)…")
        else:
            self._runner.finished.disconnect(done)
        return started

    def reverify_selected(self) -> None:
        """Re-hash the selected package in the background."""
        record = self.selected_record()
        if record is None or record.id is None:
            return
        manager, record_id = self._ctx.firmware_manager, record.id

        def work(progress: ProgressCallback, cancel: CancelToken) -> object:
            return manager.reverify(record_id, progress, cancel)

        def done(status: object) -> None:
            self._runner.finished.disconnect(done)
            ok = status is not VerificationStatus.FAILED
            self._finish_task(
                "File unchanged since import."
                if ok
                else "File is missing or has changed: marked FAILED.",
                "success" if ok else "danger",
            )

        self._runner.finished.connect(done)
        if self._runner.submit(work):
            self._start_task(f"Re-verifying {Path(record.package_path).name}…")

    def remove_selected(self) -> None:
        """Remove the selected package after confirmation."""
        record = self.selected_record()
        if record is None or record.id is None:
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Remove firmware package")
        box.setText(
            f"Remove {record.manufacturer} {record.model} {record.version} from the library?"
        )
        delete_file = QCheckBox("Also permanently delete the stored file (cannot be undone)")
        box.setCheckBox(delete_file)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        try:
            self._ctx.firmware_manager.remove(record.id, delete_file.isChecked())
        except FirmwareError as exc:
            self.task_label.setText(str(exc))
        self.reload()
