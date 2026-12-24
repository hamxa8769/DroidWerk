"""Device Manager page: confirmed ADB/Fastboot devices plus the raw USB bus."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.communication.ios_manager import LIBIMOBILEDEVICE_URL, AppleIdentity, AppleService
from app.communication.platform_tools import PLATFORM_TOOLS_URL, PlatformTools
from app.communication.usb_manager import UsbDevice
from app.core.android_service import AndroidIdentity
from app.core.device_manager import RefreshOutcome
from app.core.logging_config import mask_identifier
from app.ui.theme import PALETTE
from app.ui.widgets import Badge, PageHeader, caps_label
from app.ui.workers import BackgroundRunner

COLUMNS = ["DEVICE", "VENDOR HINT", "VID:PID", "MODE HINT", "DRIVER", "IDENTIFIER"]
ANDROID_COLUMNS = [
    "DEVICE",
    "STATE",
    "ANDROID",
    "SECURITY PATCH",
    "CHIPSET",
    "SOURCE",
    "IDENTIFIER",
]
IOS_COLUMNS = ["DEVICE", "MODEL", "iOS", "BATTERY", "STORAGE", "IDENTIFIER"]

_STATE_COLORS = {
    "device": PALETTE["success"],
    "recovery": PALETTE["signal"],
    "fastboot": PALETTE["accent"],
    "fastbootd": PALETTE["accent"],
}


def _make_table(headers: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    head = table.horizontalHeader()
    head.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    head.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    return table


def describe_identity(identity: AndroidIdentity) -> str:
    """Multi-line, already-masked description for the details card."""
    rows = [
        ("Device", identity.display_name),
        ("Source / state", f"{identity.source} · {identity.state}"),
        ("Manufacturer", identity.manufacturer),
        ("Brand", identity.brand),
        ("Model", identity.model),
        ("Codename", identity.codename),
        (
            "Android",
            f"{identity.android_version} (SDK {identity.sdk})"
            if identity.android_version
            else None,
        ),
        ("Build", identity.build_display or identity.build_id),
        ("Security patch", identity.security_patch),
        ("Chipset", identity.chipset),
        ("Baseband", identity.baseband),
        ("Bootloader", identity.bootloader_version),
        (
            "Bootloader unlocked",
            None
            if identity.bootloader_unlocked is None
            else ("yes" if identity.bootloader_unlocked else "no"),
        ),
        ("Active slot", identity.current_slot),
        ("Identifier", identity.masked_serial),
    ]
    text = "\n".join(f"{label}: {value}" for label, value in rows if value)
    if identity.guidance:
        text += f"\n\n⚠  {identity.guidance}"
    return text


class DevicePanel(QWidget):
    """Shows Android identities and USB devices. Emits ``refresh_requested`` on Refresh."""

    refresh_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._devices: list[UsbDevice] = []
        self._identities: list[AndroidIdentity] = []
        self._apple: list[AppleIdentity] = []
        self._apple_service: AppleService | None = None
        self._ios_runner = BackgroundRunner(self)
        self._ios_runner.finished.connect(self._on_backup_done)
        self._ios_runner.failed.connect(self._on_backup_failed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(12)

        header = PageHeader(
            "Device Manager",
            "Confirmed identification comes from the device over ADB or Fastboot (read-only). "
            "The USB bus below shows Windows' view, where vendor and mode are only hints.",
            eyebrow="Devices",
        )
        self.status_badge = Badge("Waiting", "muted")
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.setProperty("primary", True)
        self.refresh_button.clicked.connect(self.refresh_requested.emit)
        header.action_row.addWidget(self.status_badge)
        header.action_row.addWidget(self.refresh_button)
        layout.addWidget(header)

        # ---- Android devices (ADB / Fastboot)
        android_head = QHBoxLayout()
        android_head.addWidget(caps_label("Android devices · ADB / Fastboot"))
        android_head.addStretch(1)
        self.tools_badge = Badge("PLATFORM-TOOLS · CHECKING", "muted")
        android_head.addWidget(self.tools_badge)
        layout.addLayout(android_head)

        self.android_table = _make_table(ANDROID_COLUMNS)
        self.android_table.setMinimumHeight(120)
        self.android_table.itemSelectionChanged.connect(self._show_android_details)
        layout.addWidget(self.android_table, 1)
        self.android_hint = QLabel()
        self.android_hint.setObjectName("PageSubtitle")
        self.android_hint.setWordWrap(True)
        self.android_hint.setOpenExternalLinks(True)
        layout.addWidget(self.android_hint)

        # ---- Apple devices (iOS, read-only)
        ios_head = QHBoxLayout()
        ios_head.addWidget(caps_label("Apple devices · iOS (read-only)"))
        ios_head.addStretch(1)
        self.ios_backup_button = QPushButton("Back up iPhone…")
        self.ios_backup_button.setToolTip(
            "Official iTunes-style backup to this PC (reads data off the device; changes nothing)"
        )
        self.ios_backup_button.setEnabled(False)
        self.ios_backup_button.clicked.connect(self.backup_selected)
        ios_head.addWidget(self.ios_backup_button)
        layout.addLayout(ios_head)
        self.ios_table = _make_table(IOS_COLUMNS)
        self.ios_table.setMaximumHeight(130)
        layout.addWidget(self.ios_table)
        self.ios_hint = QLabel()
        self.ios_hint.setObjectName("PageSubtitle")
        self.ios_hint.setWordWrap(True)
        self.ios_hint.setOpenExternalLinks(True)
        layout.addWidget(self.ios_hint)
        self.ios_backup_status = QLabel()
        self.ios_backup_status.setObjectName("PageSubtitle")
        self.ios_backup_status.setWordWrap(True)
        layout.addWidget(self.ios_backup_status)

        # ---- USB bus
        usb_head = QHBoxLayout()
        usb_head.addWidget(caps_label("USB bus · Windows Plug and Play"))
        usb_head.addStretch(1)
        self.android_only = QCheckBox("Android candidates only")
        self.android_only.setChecked(True)
        self.android_only.toggled.connect(self._render)
        usb_head.addWidget(self.android_only)
        layout.addLayout(usb_head)

        self.table = _make_table(COLUMNS)
        self.table.setMinimumHeight(110)
        self.table.itemSelectionChanged.connect(self._show_details)
        layout.addWidget(self.table, 1)

        self.empty_label = QLabel()
        self.empty_label.setObjectName("PageSubtitle")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label)

        details = QFrame()
        details.setObjectName("Card")
        details.setMinimumHeight(150)
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(16, 12, 16, 12)
        details_layout.addWidget(caps_label("Details", "CardTitle"))
        self.details_text = QLabel("Select a device to see its details.")
        self.details_text.setWordWrap(True)
        self.details_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        details_layout.addWidget(self.details_text)
        details_layout.addStretch(1)
        layout.addWidget(details)

    # ---------------------------------------------------------------- public API
    def set_busy(self, busy: bool) -> None:
        """Disable the refresh button while a scan runs."""
        self.refresh_button.setEnabled(not busy)
        self.refresh_button.setText("Scanning…" if busy else "Refresh")

    def set_tools(self, tools: PlatformTools) -> None:
        """Show which platform-tools are available."""
        if tools.adb or tools.fastboot:
            self.tools_badge.update_badge(tools.summary().upper(), "info")
        else:
            self.tools_badge.update_badge("PLATFORM-TOOLS · NOT FOUND", "warning")
        self._render_android()

    def set_apple_service(self, service: AppleService) -> None:
        """Provide the iOS service so backups can run."""
        self._apple_service = service

    def _selected_ios(self) -> AppleIdentity | None:
        rows = self.ios_table.selectionModel().selectedRows()
        row = rows[0].row() if rows else 0
        return self._apple[row] if 0 <= row < len(self._apple) else None

    def backup_selected(self) -> None:
        """Run an official read-only backup of the selected iPhone to a chosen folder."""
        identity = self._selected_ios()
        if identity is None or self._apple_service is None:
            return
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder for the iPhone backup")
        if not folder:
            return
        service, udid = self._apple_service, identity.udid
        dest = Path(folder)
        if self._ios_runner.submit(lambda: service.run_backup(udid, dest)):
            self.ios_backup_button.setEnabled(False)
            self.ios_backup_status.setText(
                f"Backing up {identity.display_name} to {folder} — this can take a while…"
            )

    def _on_backup_done(self, result: object) -> None:
        if isinstance(result, tuple) and len(result) == 2:
            _ok, message = result
            self.ios_backup_status.setText(str(message))
        self._render_ios()

    def _on_backup_failed(self, message: str) -> None:
        self.ios_backup_status.setText(f"Backup failed: {message}")
        self._render_ios()

    def update_scan(self, outcome: RefreshOutcome) -> None:
        """Show a new refresh result."""
        self._identities = list(outcome.identities)
        if outcome.android is not None:
            self._android_errors = list(outcome.android.errors)
            self._tools_missing = False
        else:
            self._android_errors = []
            self._tools_missing = True
        self._render_android()
        self._apple = list(outcome.apple)
        self._render_ios()

        scan = outcome.scan
        confirmed = len(self._identities)
        if not scan.success:
            self.status_badge.update_badge("USB scan failed", "danger")
            self.empty_label.setText(f"USB discovery failed: {scan.error}")
            self.empty_label.setVisible(True)
            self.table.setEnabled(False)  # previous rows may be stale
            return
        self.table.setEnabled(True)
        self._devices = list(scan.devices)
        candidates = len(scan.android_devices)
        if confirmed:
            self.status_badge.update_badge(f"{confirmed} identified", "success")
        else:
            self.status_badge.update_badge(
                f"{candidates} Android candidate(s)", "info" if candidates else "muted"
            )
        self._render()

    def visible_devices(self) -> list[UsbDevice]:
        """USB devices currently shown, after the Android-only filter."""
        if self.android_only.isChecked():
            return [d for d in self._devices if d.is_android_candidate]
        return list(self._devices)

    # ---------------------------------------------------------------- rendering
    def _render_android(self) -> None:
        identities = self._identities
        self.android_table.setRowCount(len(identities))
        for row, ident in enumerate(identities):
            values = [
                ident.display_name,
                ident.state,
                ident.android_version or "—",
                ident.security_patch or "—",
                ident.chipset or "—",
                ident.source,
                ident.masked_serial,
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == 1:
                    item.setForeground(QColor(_STATE_COLORS.get(ident.state, PALETTE["warning"])))
                self.android_table.setItem(row, col, item)

        if getattr(self, "_tools_missing", False):
            self.android_hint.setText(
                "ADB/Fastboot not found. Install Google's "
                f"<a style='color:{PALETTE['accent']}' href='{PLATFORM_TOOLS_URL}'>"
                "SDK Platform-Tools</a> and choose its folder in Settings."
            )
        elif getattr(self, "_android_errors", []):
            self.android_hint.setText("Problem: " + "; ".join(self._android_errors))
        elif not identities:
            self.android_hint.setText(
                "No device over ADB or Fastboot. Enable Developer options → USB debugging on "
                "the phone, connect it, and accept the authorisation prompt."
            )
        else:
            guidance = [i.guidance for i in identities if i.guidance]
            self.android_hint.setText("⚠  " + guidance[0] if guidance else "")
        self.android_hint.setVisible(bool(self.android_hint.text()))

    def _render_ios(self) -> None:
        apple = self._apple
        self.ios_table.setRowCount(len(apple))
        for row, ident in enumerate(apple):
            if ident.battery_level is None:
                battery = "—"
            else:
                battery = f"{ident.battery_level}%" + (
                    " (charging)" if ident.battery_charging else ""
                )
            values = [
                ident.display_name,
                ident.product_type or "—",
                ident.os_summary or "—",
                battery,
                ident.storage_summary or "—",
                ident.masked_udid,
            ]
            for col, value in enumerate(values):
                self.ios_table.setItem(row, col, QTableWidgetItem(value))
        self.ios_table.setVisible(bool(apple))
        can_backup = (
            bool(apple)
            and self._apple_service is not None
            and self._apple_service.backup_available
            and not self._ios_runner.busy
        )
        self.ios_backup_button.setEnabled(can_backup)
        errors = [i.error for i in apple if i.error]
        if apple and errors:
            self.ios_hint.setText("⚠  " + errors[0] + "  Unlock the iPhone and tap Trust.")
        elif not apple:
            self.ios_hint.setText(
                "No iOS device. Connect an iPhone/iPad and tap Trust. Identification needs "
                f"<a style='color:{PALETTE['accent']}' href='{LIBIMOBILEDEVICE_URL}'>"
                "libimobiledevice</a> on PATH."
            )
        else:
            self.ios_hint.setText("")
        self.ios_hint.setVisible(bool(self.ios_hint.text()))

    def _render(self) -> None:
        devices = self.visible_devices()
        self.table.setRowCount(len(devices))
        for row, device in enumerate(devices):
            vendor = device.vendor
            vendor_text = f"{vendor.name} ({vendor.kind.value})" if vendor else "-"
            identifier = (
                mask_identifier(device.serial, "serial") if device.serial else "(no serial)"
            )
            values = [
                device.name,
                vendor_text,
                device.vid_pid,
                device.mode_hint.value,
                device.driver_state,
                identifier,
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == 4 and device.driver_state != "OK":
                    item.setForeground(QColor(PALETTE["warning"]))
                self.table.setItem(row, col, item)
        if devices:
            self.empty_label.setVisible(False)
        else:
            self.empty_label.setVisible(True)
            self.empty_label.setText(
                "No Android-candidate USB devices. Connect a phone with a data cable and unlock it."
                if self.android_only.isChecked()
                else "No USB devices reported."
            )

    def _show_android_details(self) -> None:
        rows = self.android_table.selectionModel().selectedRows()
        if rows and rows[0].row() < len(self._identities):
            self.table.clearSelection()
            self.details_text.setText(describe_identity(self._identities[rows[0].row()]))

    def _show_details(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        devices = self.visible_devices()
        if not rows or rows[0].row() >= len(devices):
            return
        self.android_table.clearSelection()
        d = devices[rows[0].row()]
        interfaces = (
            "\n".join(
                f"   • {i.name}" + (f"  (problem code {i.problem_code})" if i.problem_code else "")
                for i in d.interfaces
            )
            or "   (none reported)"
        )
        self.details_text.setText(
            f"{d.name}\nManufacturer string: {d.manufacturer or '-'}\n"
            f"Windows status: {d.status or '-'}   ·   Driver: {d.driver_state}\n"
            f"Interfaces:\n{interfaces}"
        )
