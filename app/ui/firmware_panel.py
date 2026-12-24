"""Firmware Manager page: import, verify, check compatibility and remove packages."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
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
from app.firmware.pixel_catalog import (
    TERMS_URL,
    FirmwareKind,
    PixelCatalog,
    PixelCatalogError,
    PixelImage,
    TermsNotAcceptedError,
)
from app.ui.theme import PALETTE
from app.ui.widgets import Badge, PageHeader, caps_label
from app.ui.workers import ProgressRunner


def is_pixel(identity: AndroidIdentity | None) -> bool:
    """True when the device looks like a Google Pixel (brand/manufacturer Google, has codename)."""
    if identity is None or not identity.codename:
        return False
    maker = (identity.manufacturer or identity.brand or "").lower()
    return maker == "google"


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


class PixelDownloadDialog(QDialog):
    """Pick an official Pixel build after accepting Google's terms. Fetch runs on open."""

    def __init__(
        self, catalog: PixelCatalog, identity: AndroidIdentity, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._catalog = catalog
        self._identity = identity
        self._images: list[PixelImage] = []
        self.setWindowTitle("Download official Pixel firmware")
        self.setMinimumWidth(680)
        layout = QVBoxLayout(self)

        intro = QLabel(
            f"Official builds for <b>{identity.display_name}</b> "
            f"(codename <code>{identity.codename}</code>) from Google."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        terms = QLabel(
            "These come from Google's firmware pages, which require accepting Google's "
            f"<a style='color:{PALETTE['accent']}' href='{TERMS_URL}'>Terms and Conditions</a>."
        )
        terms.setWordWrap(True)
        terms.setOpenExternalLinks(True)
        layout.addWidget(terms)
        self.accept_terms = QCheckBox("I have read and accept Google's Terms and Conditions.")
        self.accept_terms.toggled.connect(self._update_ok)
        layout.addWidget(self.accept_terms)

        row = QHBoxLayout()
        row.addWidget(QLabel("Type"))
        self.kind = QComboBox()
        self.kind.addItem("Factory image (clean flash)", FirmwareKind.FACTORY)
        self.kind.addItem("Full OTA (no data loss, locked bootloader)", FirmwareKind.OTA)
        row.addWidget(self.kind, 1)
        self.find_button = QPushButton("Find builds")
        self.find_button.clicked.connect(self.find_builds)
        row.addWidget(self.find_button)
        layout.addLayout(row)

        self.list = QListWidget()
        self.list.setMinimumHeight(240)
        self.list.itemSelectionChanged.connect(self._update_ok)
        layout.addWidget(self.list, 1)
        self.status = QLabel("Accept the terms, choose a type, then Find builds.")
        self.status.setObjectName("PageSubtitle")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Download")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._update_ok()

    def find_builds(self) -> None:
        """Fetch and list the matching builds for the chosen type."""
        if not self.accept_terms.isChecked():
            self.status.setText("Please accept Google's terms first.")
            return
        kind = self.kind.currentData()
        self.list.clear()
        self.find_button.setEnabled(False)
        self.status.setText("Fetching the build list from Google…")
        from PySide6.QtWidgets import QApplication

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._images = self._catalog.images_for(self._identity.codename or "", kind, True)
        except TermsNotAcceptedError:
            self.status.setText("Please accept Google's terms first.")
            return
        except PixelCatalogError as exc:
            self.status.setText(str(exc))
            return
        finally:
            QApplication.restoreOverrideCursor()
            self.find_button.setEnabled(True)
        current = (self._identity.build_id or "").lower()
        for image in self._images:
            label = f"{image.version}  ·  {image.kind.value}"
            if image.build and image.build.lower() == current:
                label += "   ·  current build"
            self.list.addItem(label)
        self.status.setText(
            f"{len(self._images)} build(s). Pick one and click Download."
            if self._images
            else "No official builds found for this device."
        )
        self._update_ok()

    def chosen(self) -> PixelImage | None:
        """The selected build, if any."""
        row = self.list.currentRow()
        return self._images[row] if 0 <= row < len(self._images) else None

    def _update_ok(self) -> None:
        ok = self.accept_terms.isChecked() and self.chosen() is not None
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(ok)


class FirmwarePanel(QWidget):
    """Firmware library with background import/verify and compatibility checks."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._active: AndroidIdentity | None = None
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
        self.pixel_button = QPushButton("Pixel firmware…")
        self.pixel_button.setToolTip("Find and download official Google Pixel firmware")
        self.pixel_button.clicked.connect(self.open_pixel_download)
        self.import_button = QPushButton("Import package…")
        self.import_button.setProperty("primary", True)
        self.import_button.clicked.connect(self.open_import)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search manufacturer, model, version…")
        self.search.setMinimumWidth(240)
        self.search.textChanged.connect(self.reload)
        header.action_row.addWidget(self.search)
        header.action_row.addWidget(self.count_badge)
        header.action_row.addWidget(self.pixel_button)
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
    def set_active(self, identity: AndroidIdentity | None) -> None:
        """Set the device compared against the selected package."""
        changed = identity != self._active
        self._active = identity
        self.pixel_button.setEnabled(is_pixel(identity) and not self._runner.busy)
        if changed:
            self._show_selected()

    # ---------------------------------------------------------------- pixel download
    def open_pixel_download(self) -> None:
        """Pick an official Pixel build, then download, verify and add it to the library."""
        if not is_pixel(self._active) or self._active is None:
            return
        dialog = PixelDownloadDialog(self._ctx.pixel_catalog, self._active, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        image = dialog.chosen()
        if image is None:
            return
        self.start_pixel_download(image)

    def start_pixel_download(self, image: PixelImage) -> bool:
        """Download ``image`` and import it into the library, on a worker thread."""
        catalog = self._ctx.pixel_catalog
        downloads = self._ctx.paths.data_dir / "downloads"
        manager = self._ctx.firmware_manager

        def work(progress: ProgressCallback, cancel: CancelToken) -> object:
            path = catalog.download(image, downloads, progress, cancel)
            try:
                return manager.import_package(
                    ImportRequest(
                        path=path,
                        source=image.url,
                        expected_sha256=image.sha256,
                        manufacturer="Google",
                        model=image.device,
                        version=image.build or image.version,
                    ),
                    progress,
                    cancel,
                )
            finally:
                path.unlink(missing_ok=True)  # the library keeps its own verified copy

        def done(result: object) -> None:
            self._runner.finished.disconnect(done)
            if isinstance(result, ImportResult):
                self._finish_task(
                    f"Downloaded and imported #{result.record.id}: {image.device} {image.build}.",
                    "success",
                )

        self._runner.finished.connect(done)
        started = self._runner.submit(work)
        if started:
            self._start_task(f"Downloading {image.file_name} from Google (verified SHA-256)…")
        else:
            self._runner.finished.disconnect(done)
        return started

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
        self.pixel_button.setEnabled(is_pixel(self._active) and not self._runner.busy)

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
        identity = self._active if (self._active and self._active.codename) else None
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
