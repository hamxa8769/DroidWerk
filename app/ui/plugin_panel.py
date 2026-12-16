"""Plugin Manager page: registry, status, enable/disable and capability details."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.application import AppContext
from app.core.plugin_manager import PluginState
from app.ui.theme import PALETTE
from app.ui.widgets import Badge, PageHeader, caps_label

COLUMNS = ["PLUGIN", "KIND", "VERSION", "STATUS", "DESCRIPTION"]


def capabilities_html(ctx: AppContext, state: PluginState) -> str:
    """Supported and unsupported operations of a loaded plugin."""
    if state.plugin is None:
        return f"<p style='color:{PALETTE['text_muted']}'>Status: {state.status}</p>"
    result = ctx.plugin_manager.call(state.plugin, "get_supported_operations")
    if not result.success:
        return f"<p style='color:{PALETTE['danger']}'>{result.error}</p>"
    supported = result.data.get("supported", [])
    unsupported = result.data.get("unsupported", [])
    parts = ["<p><b>Supported operations</b></p>"]
    if supported:
        parts.append(
            "<ul>"
            + "".join(
                f"<li>{s['title']}" + ("" if s["live"] else " <i>(plan only)</i>") + "</li>"
                for s in supported
            )
            + "</ul>"
        )
    else:
        parts.append(
            f"<p style='color:{PALETTE['text_muted']}'>Identification and guidance only.</p>"
        )
    if unsupported:
        parts.append("<p><b>Not supported, and why</b></p>")
        for u in unsupported:
            parts.append(
                f"<p><span style='color:{PALETTE['warning']}'><b>{u['name']}</b></span><br>"
                f"{u['reason']}<br><span style='color:{PALETTE['text_muted']}'>Documentation "
                f"required: {u['documentation_required']}</span><br>"
                f"<span style='color:{PALETTE['accent']}'>→ {u['alternatives']}</span></p>"
            )
    return "".join(parts)


class PluginPanel(QWidget):
    """Shows every discovered plugin and lets the user enable or disable it."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._states: list[PluginState] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(12)
        header = PageHeader(
            "Plugin Manager",
            "Manufacturer plugins and chipset engines load independently. A broken plugin is "
            "isolated and reported here; it never stops the app.",
            eyebrow="System",
        )
        self.summary = Badge("", "info")
        self.reload_button = QPushButton("Reload plugins")
        self.reload_button.clicked.connect(self.reload_plugins)
        self.toggle_button = QPushButton("Disable")
        self.toggle_button.clicked.connect(self.toggle_selected)
        for w in (self.summary, self.toggle_button, self.reload_button):
            header.action_row.addWidget(w)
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
        head.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._show_selected)
        self.table.setMinimumHeight(300)
        layout.addWidget(self.table, 2)

        details = QFrame()
        details.setObjectName("Card")
        dl = QVBoxLayout(details)
        dl.setContentsMargins(18, 14, 18, 14)
        dl.addWidget(caps_label("Capabilities", "CardTitle"))
        self.details = QLabel("Select a plugin.")
        self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.TextFormat.RichText)
        dl.addWidget(self.details)
        layout.addWidget(details, 1)
        self.refresh()

    def refresh(self) -> None:
        """Re-read plugin states."""
        self._states = self._ctx.plugin_manager.states()
        self.table.setRowCount(len(self._states))
        for row, st in enumerate(self._states):
            values = [st.folder, st.kind, st.version, st.status, st.description]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == 3:
                    color = (
                        PALETTE["success"]
                        if st.loaded
                        else PALETTE["text_muted"]
                        if st.status == "disabled"
                        else PALETTE["danger"]
                    )
                    item.setForeground(QColor(color))
                self.table.setItem(row, col, item)
        loaded = sum(1 for s in self._states if s.loaded)
        self.summary.update_badge(
            f"{loaded}/{len(self._states)} LOADED",
            "success" if loaded == len(self._states) else "warning",
        )
        self._show_selected()

    def reload_plugins(self) -> None:
        """Reload every plugin from disk."""
        self._ctx.plugin_manager.load_all()
        self.refresh()

    def selected_state(self) -> PluginState | None:
        """The highlighted plugin."""
        rows = self.table.selectionModel().selectedRows()
        return self._states[rows[0].row()] if rows and rows[0].row() < len(self._states) else None

    def toggle_selected(self) -> None:
        """Enable or disable the selected plugin."""
        state = self.selected_state()
        if state is None:
            return
        row = self._states.index(state)
        self._ctx.plugin_manager.set_enabled(state.folder, state.status == "disabled")
        self.refresh()
        self.table.selectRow(row)

    def _show_selected(self) -> None:
        state = self.selected_state()
        self.toggle_button.setEnabled(
            state is not None and (state.loaded or state.status == "disabled")
        )
        self.toggle_button.setText("Enable" if state and state.status == "disabled" else "Disable")
        self.details.setText(capabilities_html(self._ctx, state) if state else "Select a plugin.")
