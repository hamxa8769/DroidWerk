"""Manufacturer Tools page: plugins matching the connected device and their operations."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.core.android_service import AndroidIdentity
from app.core.application import AppContext
from app.core.plugin_manager import PluginState
from app.ui.plugin_panel import capabilities_html
from app.ui.theme import PALETTE
from app.ui.widgets import Badge, PageHeader, caps_label
from plugins.base.manufacturer import OPERATION_FACTORIES, ManufacturerPlugin


class ToolsPanel(QWidget):
    """Shows which plugins handle the selected device. ``run_requested(op)`` starts an operation."""

    run_requested = Signal(object, object)  # DeviceOperation, AndroidIdentity

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._identities: list[AndroidIdentity] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(12)
        header = PageHeader(
            "Manufacturer Tools",
            "Brand and chipset plugins matched to the connected device. Every operation runs "
            "through the 10-step safety workflow on the Flash & Recovery page.",
            eyebrow="Plugins",
        )
        self.device_combo = QComboBox()
        self.device_combo.setMinimumWidth(320)
        self.device_combo.currentIndexChanged.connect(self.refresh_cards)
        header.action_row.addWidget(self.device_combo)
        layout.addWidget(header)
        self.status = QLabel()
        self.status.setObjectName("PageSubtitle")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.cards = QVBoxLayout()
        self.cards.setSpacing(12)
        layout.addLayout(self.cards)
        layout.addStretch(1)
        self.refresh_cards()

    def set_identities(self, identities: tuple[AndroidIdentity, ...]) -> None:
        """Update the device selector (keeps the current choice when possible)."""
        keys = [f"{i.serial}|{i.source}|{i.state}" for i in identities]
        if keys == [f"{i.serial}|{i.source}|{i.state}" for i in self._identities]:
            return
        current = self.device_combo.currentData()
        self._identities = list(identities)
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        for ident, key in zip(identities, keys, strict=True):
            self.device_combo.addItem(f"{ident.display_name} · {ident.source}/{ident.state}", key)
        self.device_combo.setCurrentIndex(max(self.device_combo.findData(current), 0))
        self.device_combo.blockSignals(False)
        self.refresh_cards()

    def selected_identity(self) -> AndroidIdentity | None:
        """The chosen device."""
        index = self.device_combo.currentIndex()
        return self._identities[index] if 0 <= index < len(self._identities) else None

    def matched_states(self) -> list[tuple[PluginState, dict[str, Any]]]:
        """Plugin states matching the selected device, with detection data."""
        identity = self.selected_identity()
        if identity is None:
            return []
        matches = self._ctx.plugin_manager.matching({"identity": identity})
        by_name = {s.folder: s for s in self._ctx.plugin_manager.states()}
        return [(by_name[p.metadata.name], r.data) for p, r in matches]

    def refresh_cards(self) -> None:
        """Rebuild the plugin cards for the selected device."""
        while self.cards.count():
            item = self.cards.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().deleteLater()  # type: ignore[union-attr]
        identity = self.selected_identity()
        if identity is None:
            self.status.setText("Connect a device over ADB or Fastboot to see matching plugins.")
            return
        matched = self.matched_states()
        if not matched:
            self.status.setText(
                f"No plugin matches {identity.display_name}. Generic operations remain available "
                "on the Flash & Recovery page."
            )
            return
        self.status.setText(f"{len(matched)} plugin(s) match {identity.display_name}.")
        for state, data in matched:
            self.cards.addWidget(self._card(state, data, identity))

    def _card(self, state: PluginState, data: dict[str, Any], identity: AndroidIdentity) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 14, 18, 14)
        top = QHBoxLayout()
        title = QLabel(state.description or state.folder)
        title.setStyleSheet("font-weight: 600; font-size: 12pt;")
        top.addWidget(title)
        top.addWidget(Badge(state.kind.upper(), "muted"))
        conf = data.get("confidence", "")
        top.addWidget(
            Badge(f"MATCH · {conf.upper()}", "success" if conf == "confirmed" else "info")
        )
        top.addStretch(1)
        layout.addLayout(top)
        plugin = state.plugin
        if isinstance(plugin, ManufacturerPlugin):
            row = QHBoxLayout()
            row.addWidget(caps_label("Run", "CardTitle"))
            for key in plugin.operations:
                op = OPERATION_FACTORIES[key]()
                button = QPushButton(op.title)
                button.setToolTip(op.description)
                button.clicked.connect(
                    lambda _=False, o=op: self.run_requested.emit(o, self.selected_identity())
                )
                row.addWidget(button)
            row.addStretch(1)
            layout.addLayout(row)
            diag = self._ctx.plugin_manager.call(plugin, "get_diagnostic_information", {})
            notes = diag.data.get("notes", []) if diag.success else []
            if notes:
                note = QLabel("<br>".join(f"• {n}" for n in notes))
                note.setWordWrap(True)
                note.setStyleSheet(f"color: {PALETTE['text_muted']};")
                layout.addWidget(note)
        elif plugin is not None:
            diag = self._ctx.plugin_manager.call(plugin, "get_diagnostic_information", {})
            modes = diag.data.get("service_modes", {}) if diag.success else {}
            text = "<br>".join(f"<b>{k}</b>: {v}" for k, v in modes.items())
            label = QLabel(text or "No service-mode notes.")
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.RichText)
            layout.addWidget(label)
        caps = QLabel(capabilities_html(self._ctx, state))
        caps.setWordWrap(True)
        caps.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(caps)
        del identity
        return card
