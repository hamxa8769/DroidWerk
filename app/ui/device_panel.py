"""Device Manager page: live USB device list with vendor, mode and driver hints."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFrame,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.communication.usb_manager import UsbDevice
from app.core.device_manager import RefreshOutcome
from app.core.logging_config import mask_identifier
from app.ui.theme import PALETTE
from app.ui.widgets import Badge, PageHeader, caps_label

COLUMNS = ["DEVICE", "VENDOR HINT", "VID:PID", "MODE HINT", "DRIVER", "IDENTIFIER"]


class DevicePanel(QWidget):
    """Table of USB devices. Emits ``refresh_requested`` when the user asks for a rescan."""

    refresh_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._devices: list[UsbDevice] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(12)

        header = PageHeader(
            "Device Manager",
            "USB devices reported by Windows. Vendor and mode are hints from USB IDs and "
            "driver names; confirmed identification over ADB/Fastboot arrives in Phase 2.",
            eyebrow="USB bus",
        )
        self.status_badge = Badge("Waiting", "muted")
        self.android_only = QCheckBox("Android candidates only")
        self.android_only.setChecked(True)
        self.android_only.toggled.connect(self._render)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.setProperty("primary", True)
        self.refresh_button.clicked.connect(self.refresh_requested.emit)
        header.action_row.addWidget(self.status_badge)
        header.action_row.addWidget(self.android_only)
        header.action_row.addWidget(self.refresh_button)
        layout.addWidget(header)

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
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._show_details)
        layout.addWidget(self.table, 2)

        self.empty_label = QLabel()
        self.empty_label.setObjectName("PageSubtitle")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label)

        details = QFrame()
        details.setObjectName("Card")
        details.setMinimumHeight(170)
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(16, 12, 16, 12)
        title = caps_label("Details", "CardTitle")
        self.details_text = QLabel("Select a device to see its USB interfaces.")
        self.details_text.setWordWrap(True)
        self.details_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        details_layout.addWidget(title)
        details_layout.addWidget(self.details_text)
        layout.addWidget(details, 1)

    def set_busy(self, busy: bool) -> None:
        """Disable the refresh button while a scan runs."""
        self.refresh_button.setEnabled(not busy)
        self.refresh_button.setText("Scanning..." if busy else "Refresh")

    def update_scan(self, outcome: RefreshOutcome) -> None:
        """Show a new scan result."""
        scan = outcome.scan
        if not scan.success:
            self.status_badge.update_badge("Scan failed", "danger")
            self.empty_label.setText(f"USB discovery failed: {scan.error}")
            self.empty_label.setVisible(True)
            # Keep the previous rows visible but make clear they may be stale.
            self.table.setEnabled(False)
            return
        self.table.setEnabled(True)
        self._devices = list(scan.devices)
        count = len(scan.android_devices)
        self.status_badge.update_badge(
            f"{count} Android candidate(s)", "success" if count else "muted"
        )
        self._render()

    def visible_devices(self) -> list[UsbDevice]:
        """Devices currently shown, after the Android-only filter."""
        if self.android_only.isChecked():
            return [d for d in self._devices if d.is_android_candidate]
        return list(self._devices)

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
                "No Android devices detected. Connect a phone with a data cable, unlock it, "
                "and choose File Transfer or enable USB debugging."
                if self.android_only.isChecked()
                else "No USB devices reported."
            )
        self._show_details()

    def _show_details(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        devices = self.visible_devices()
        if not rows or rows[0].row() >= len(devices):
            self.details_text.setText("Select a device to see its USB interfaces.")
            return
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
