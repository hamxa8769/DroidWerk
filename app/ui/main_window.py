"""Main window: sidebar navigation, top bar, page stack, live console and status bar."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QThreadPool, QTimer
from PySide6.QtGui import QCloseEvent, QColor, QIcon, QKeySequence, QShortcut, QTextCharFormat
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app import APP_NAME, APP_TAGLINE, __version__
from app.core.android_service import AndroidIdentity
from app.core.application import AppContext
from app.core.device_manager import RefreshOutcome
from app.core.logging_config import attach_handler, get_logger
from app.core.updater import CheckStatus, UpdateCheck
from app.ui.active_device import ActiveDeviceModel
from app.ui.dashboard import DashboardPage
from app.ui.device_panel import DevicePanel
from app.ui.diagnostics_panel import DiagnosticsPanel
from app.ui.firmware_panel import FirmwarePanel
from app.ui.history_panel import HistoryPanel
from app.ui.live_panel import LivePanel
from app.ui.plugin_panel import PluginPanel
from app.ui.recovery_panel import RecoveryPanel
from app.ui.settings_panel import SettingsPanel
from app.ui.theme import PALETTE, nav_icon
from app.ui.tools_panel import ToolsPanel
from app.ui.widgets import Badge, GridCanvas, caps_label
from app.ui.workers import BackgroundRunner, QtLogHandler

log = get_logger("ui")

LEVEL_COLORS = {
    "DEBUG": PALETTE["text_dim"],
    "INFO": "#C9D4E0",
    "WARNING": PALETTE["warning"],
    "ERROR": PALETTE["danger"],
    "CRITICAL": PALETTE["danger"],
}

# (key, label, glyph, section)
NAVIGATION = (
    ("dashboard", "Dashboard", "dashboard", "Overview"),
    ("devices", "Device Manager", "device", "Overview"),
    ("firmware", "Firmware Manager", "firmware", "Service"),
    ("recovery", "Flash & Recovery", "flash", "Service"),
    ("diagnostics", "Diagnostics", "diagnostics", "Service"),
    ("live", "Live Device", "live", "Service"),
    ("tools", "Manufacturer Tools", "tools", "Service"),
    ("history", "Repair History", "history", "Records"),
    ("plugins", "Plugin Manager", "plugins", "System"),
    ("settings", "Settings", "settings", "System"),
)


def _scrollable(page: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidget(page)
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.viewport().setAutoFillBackground(False)
    page.setAutoFillBackground(False)
    return area


class MainWindow(QMainWindow):
    """Top-level window. Owns the USB polling timer and routes results to pages."""

    def __init__(
        self,
        ctx: AppContext,
        icon_path: str | None = None,
        parent: QWidget | None = None,
        check_updates: bool = True,
    ) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.active = ActiveDeviceModel(self)
        self._logo_path = str(ctx.paths.assets_dir / "branding" / "logo.svg")
        self.setWindowTitle(f"{APP_NAME} · {APP_TAGLINE}")
        if icon_path:
            self.setWindowIcon(QIcon(icon_path))
        self.resize(1360, 860)
        self.setMinimumSize(1080, 700)

        self._runner = BackgroundRunner(self)
        self._runner.finished.connect(self._on_refresh_finished)
        self._runner.failed.connect(self._on_refresh_failed)

        root = QWidget()
        root.setObjectName("Root")
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(self._build_sidebar())

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        right_layout.addWidget(self._build_top_bar())

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setHandleWidth(1)
        canvas = GridCanvas()
        canvas_layout = QVBoxLayout(canvas)
        canvas_layout.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        canvas_layout.addWidget(self.stack)
        splitter.addWidget(canvas)
        splitter.addWidget(self._build_console())
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([660, 170])
        right_layout.addWidget(splitter, 1)
        root_layout.addWidget(right, 1)
        self.setCentralWidget(root)

        self._build_pages()
        self._build_status_bar()

        self.nav.currentRowChanged.connect(self._on_nav_changed)
        self.nav.setCurrentRow(0)

        self._install_shortcuts()
        self.settings_panel.updates.update_available.connect(self._on_update_available)
        self._update_runner = BackgroundRunner(self)
        self._update_runner.finished.connect(self._on_startup_update_check)
        if check_updates and ctx.settings.check_updates_on_start:
            QTimer.singleShot(2500, self._start_update_check)
        for message in ctx.startup_messages:
            log.warning(message)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.request_refresh)
        self._apply_settings()
        self._show_tools()
        QTimer.singleShot(0, self.request_refresh)

    # ------------------------------------------------------------------ layout
    def _build_sidebar(self) -> QWidget:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(248)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(0, 22, 0, 16)
        layout.setSpacing(0)

        brand = QHBoxLayout()
        brand.setContentsMargins(20, 0, 16, 0)
        brand.setSpacing(12)
        logo = QSvgWidget(self._logo_path)
        logo.setFixedSize(40, 40)
        brand.addWidget(logo)
        names = QVBoxLayout()
        names.setSpacing(0)
        name = QLabel(f"Droid<span style='color:{PALETTE['accent']}'>Werk</span>")
        name.setObjectName("BrandName")
        name.setTextFormat(Qt.TextFormat.RichText)
        names.addWidget(name)
        names.addWidget(caps_label(APP_TAGLINE, "BrandTagline", 1.8))
        brand.addLayout(names, 1)
        layout.addLayout(brand)
        layout.addSpacing(26)

        self.nav = QListWidget()
        self.nav.setObjectName("NavList")
        self.nav.setIconSize(QSize(18, 18))
        self.nav.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._nav_keys: list[str] = []
        section = None
        for key, label, glyph, sec in NAVIGATION:
            if sec != section:
                section = sec
                header = QListWidgetItem(sec.upper())
                header.setFlags(Qt.ItemFlag.NoItemFlags)
                header.setForeground(QColor(PALETTE["text_dim"]))
                font = header.font()
                font.setPointSizeF(7)
                font.setBold(True)
                font.setLetterSpacing(font.SpacingType.AbsoluteSpacing, 2)
                header.setFont(font)
                header.setSizeHint(QSize(0, 34))
                self.nav.addItem(header)
                self._nav_keys.append("")
            item = QListWidgetItem(nav_icon(glyph), f"  {label}")
            item.setSizeHint(QSize(0, 40))
            self.nav.addItem(item)
            self._nav_keys.append(key)
        layout.addWidget(self.nav, 1)

        footer = QLabel(f"v{__version__} · Personal Edition")
        footer.setObjectName("SidebarFooter")
        footer.setContentsMargins(22, 8, 16, 0)
        layout.addWidget(footer)
        return sidebar

    def _build_top_bar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("TopBar")
        bar.setFixedHeight(52)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(32, 0, 24, 0)
        layout.setSpacing(10)
        crumb = QLabel(APP_NAME)
        crumb.setObjectName("Breadcrumb")
        sep = QLabel("/")
        sep.setObjectName("Breadcrumb")
        self.crumb_current = QLabel("Dashboard")
        self.crumb_current.setObjectName("BreadcrumbCurrent")
        layout.addWidget(crumb)
        layout.addWidget(sep)
        layout.addWidget(self.crumb_current)
        layout.addStretch(1)
        layout.addWidget(caps_label("Device", "Breadcrumb", 1.5))
        self.device_combo = QComboBox()
        self.device_combo.setMinimumWidth(240)
        self.device_combo.setToolTip("The active device every page works with")
        self.device_combo.activated.connect(self._on_device_combo)
        layout.addWidget(self.device_combo)
        self.active.identities_changed.connect(self._rebuild_device_combo)
        self.active.current_changed.connect(self._on_active_changed)
        self._rebuild_device_combo(())
        self.update_button = QPushButton("")
        self.update_button.setProperty("primary", True)
        self.update_button.setVisible(False)
        self.update_button.clicked.connect(lambda: self.show_page("settings"))
        layout.addWidget(self.update_button)
        self.tools_chip = Badge("ADB · CHECKING", "muted")
        self.usb_chip = Badge("USB · STARTING", "muted")
        layout.addWidget(self.tools_chip)
        self.safety_chip = Badge("", "success")
        layout.addWidget(self.usb_chip)
        layout.addWidget(self.safety_chip)
        return bar

    def _build_console(self) -> QWidget:
        console = QWidget()
        layout = QVBoxLayout(console)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        header = QFrame()
        header.setObjectName("ConsoleHeader")
        header.setFixedHeight(32)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(20, 0, 12, 0)
        header_layout.addWidget(caps_label("Live console", "ConsoleTitle", 2))
        header_layout.addStretch(1)
        clear = QPushButton("Clear")
        clear.setObjectName("ConsoleToggle")
        header_layout.addWidget(clear)
        layout.addWidget(header)

        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("LogView")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        self.log_view.setPlaceholderText(
            "Structured log output appears here (personal data redacted)."
        )
        clear.clicked.connect(self.log_view.clear)
        layout.addWidget(self.log_view, 1)

        self._log_handler = QtLogHandler()
        self._log_handler.bridge.record.connect(self._append_log)
        attach_handler(self._log_handler)
        return console

    def _build_pages(self) -> None:
        ctx = self._ctx
        self.dashboard = DashboardPage(ctx)
        self.device_panel = DevicePanel()
        self.device_panel.refresh_requested.connect(self.request_refresh)
        self.device_panel.set_apple_service(ctx.apple_service)
        self.history_panel = HistoryPanel(ctx)
        self.firmware_panel = FirmwarePanel(ctx)
        self.diagnostics_panel = DiagnosticsPanel(ctx)
        self.live_panel = LivePanel(ctx)
        self.recovery_panel = RecoveryPanel(ctx)
        self.plugin_panel = PluginPanel(ctx)
        self.tools_panel = ToolsPanel(ctx)
        self.tools_panel.run_requested.connect(self._run_from_tools)
        self.settings_panel = SettingsPanel(ctx)
        self.settings_panel.settings_changed.connect(self._apply_settings)
        self.settings_panel.tools_changed.connect(self._on_tools_changed)
        self.pages: dict[str, QWidget] = {
            "dashboard": self.dashboard,
            "devices": self.device_panel,
            "firmware": self.firmware_panel,
            "recovery": self.recovery_panel,
            "diagnostics": self.diagnostics_panel,
            "live": self.live_panel,
            "tools": self.tools_panel,
            "history": self.history_panel,
            "plugins": self.plugin_panel,
            "settings": self.settings_panel,
        }
        self._page_index: dict[str, int] = {}
        for key, page in self.pages.items():
            self._page_index[key] = self.stack.addWidget(_scrollable(page))

    def _build_status_bar(self) -> None:
        bar = self.statusBar()
        bar.setSizeGripEnabled(False)
        self.status_scan = QLabel("Waiting for first scan…")
        self.status_backend = QLabel(f"Backend: {self._ctx.usb.backend_name}")
        self.status_db = QLabel(f"DB schema v{self._ctx.database.schema_version()}")
        bar.addWidget(self.status_scan, 1)
        bar.addPermanentWidget(self.status_backend)
        bar.addPermanentWidget(self.status_db)
        bar.addPermanentWidget(QLabel(f"{APP_NAME} {__version__}  "))

    # ------------------------------------------------------------------ behaviour
    def show_page(self, key: str) -> None:
        """Navigate to the page with ``key`` (as listed in :data:`NAVIGATION`)."""
        self.nav.setCurrentRow(self._nav_keys.index(key))

    def current_page_key(self) -> str:
        """Key of the visible page."""
        return self._nav_keys[self.nav.currentRow()]

    def _on_nav_changed(self, row: int) -> None:
        if row < 0:
            return
        key = self._nav_keys[row]
        if not key:  # section header: skip to the next real item
            self.nav.setCurrentRow(row + 1)
            return
        self.stack.setCurrentIndex(self._page_index[key])
        self.crumb_current.setText(next(lbl for k, lbl, _, _ in NAVIGATION if k == key))
        if key == "dashboard":
            self.dashboard.refresh_storage()
        if key == "recovery":
            self.recovery_panel.reload_firmware()
        if key == "history":
            self.history_panel.reload()

    def _start_update_check(self) -> None:
        updater, include = self._ctx.updater, self._ctx.settings.include_prereleases
        self._update_runner.submit(lambda: updater.check(include))

    def _on_startup_update_check(self, result: object) -> None:
        if isinstance(result, UpdateCheck):
            self.settings_panel.updates.show_check(result)
            if result.status is CheckStatus.ERROR:
                log.info("Startup update check: %s", result.message)

    def _on_update_available(self, version: str) -> None:
        self.update_button.setText(f"Update available · v{version}")
        self.update_button.setVisible(True)

    def _install_shortcuts(self) -> None:
        """Ctrl+R refreshes; Ctrl+1 to Ctrl+9 open the nine pages."""
        refresh = QShortcut(QKeySequence("Ctrl+R"), self)
        refresh.activated.connect(self.request_refresh)
        self._shortcuts = [refresh]
        for index, (key, *_rest) in enumerate(NAVIGATION, start=1):
            if index > 9:  # Ctrl+1..9 only; Qt has no usable Ctrl+10
                break
            shortcut = QShortcut(QKeySequence(f"Ctrl+{index}"), self)
            shortcut.activated.connect(lambda k=key: self.show_page(k))
            self._shortcuts.append(shortcut)
        for item_index, key in enumerate(self._nav_keys):
            if key:
                position = [k for k, *_ in NAVIGATION].index(key) + 1
                if position <= 9:
                    self.nav.item(item_index).setToolTip(f"Ctrl+{position}")

    # ------------------------------------------------------------------ active device
    def _rebuild_device_combo(self, identities: tuple[AndroidIdentity, ...]) -> None:
        """Repopulate the top-bar picker from the connected devices."""
        combo = self.device_combo
        combo.blockSignals(True)
        combo.clear()
        if not identities:
            combo.addItem("No device connected", None)
            combo.setEnabled(False)
        else:
            for ident in identities:
                combo.addItem(
                    f"{ident.display_name} · {ident.source}/{ident.state}",
                    ActiveDeviceModel.key_of(ident),
                )
            combo.setEnabled(True)
            index = combo.findData(self.active.current_key)
            combo.setCurrentIndex(max(index, 0))
        combo.blockSignals(False)

    def _on_device_combo(self, index: int) -> None:
        """User picked a device in the top bar."""
        self.active.set_current_key(self.device_combo.itemData(index))

    def _on_active_changed(self, identity: object) -> None:
        """Sync the picker and fan the active device out to every page."""
        index = self.device_combo.findData(self.active.current_key)
        if index >= 0 and index != self.device_combo.currentIndex():
            self.device_combo.blockSignals(True)
            self.device_combo.setCurrentIndex(index)
            self.device_combo.blockSignals(False)
        self._broadcast_active(identity if isinstance(identity, AndroidIdentity) else None)

    def _broadcast_active(self, identity: AndroidIdentity | None) -> None:
        self.dashboard.set_active(identity)
        self.firmware_panel.set_active(identity)
        self.recovery_panel.set_active(identity)
        self.tools_panel.set_active(identity)
        self.live_panel.set_active(identity)

    def _run_from_tools(self, op: object, identity: object) -> None:
        """Open Flash & Recovery and start an operation chosen on the Manufacturer Tools page."""
        if isinstance(identity, AndroidIdentity):
            self.active.set_current_key(ActiveDeviceModel.key_of(identity))
        self.show_page("recovery")
        self.recovery_panel.start_operation(op)  # type: ignore[arg-type]

    def _show_tools(self) -> None:
        tools = self._ctx.tools
        if tools.adb is not None:
            self.tools_chip.update_badge(tools.adb.label().upper(), "info")
        elif tools.fastboot is not None:
            self.tools_chip.update_badge("ADB · MISSING", "warning")
        else:
            self.tools_chip.update_badge("ADB · NOT FOUND", "warning")
        self.device_panel.set_tools(tools)

    def _on_tools_changed(self) -> None:
        self._show_tools()
        self.request_refresh()

    def _apply_settings(self) -> None:
        settings = self._ctx.settings
        self._timer.setInterval(settings.usb_poll_interval_ms)
        if settings.auto_refresh:
            self._timer.start()
        else:
            self._timer.stop()
        self.safety_chip.update_badge(
            "DRY-RUN" if settings.dry_run else "LIVE", "success" if settings.dry_run else "warning"
        )
        self.dashboard.refresh_safety()
        self.recovery_panel.refresh_safety()

    def request_refresh(self) -> None:
        """Start a background USB scan unless one is already running."""
        if self._runner.submit(self._ctx.device_manager.refresh):
            self.device_panel.set_busy(True)

    def _on_refresh_finished(self, outcome: object) -> None:
        self.device_panel.set_busy(False)
        if not isinstance(outcome, RefreshOutcome):
            return
        self.active.set_identities(outcome.identities)
        self.dashboard.update_scan(outcome, self.active.current)
        self._broadcast_active(self.active.current)
        self._ctx.diagnostics_service.observe(outcome)
        self.diagnostics_panel.set_outcome(outcome)
        auto = self._ctx.diagnostics_service.run(outcome, self._ctx.tools)
        recs = auto.recommendations
        self.dashboard.show_diagnosis(
            auto.worst.label, len(auto.findings), recs[0] if recs else None
        )
        self.device_panel.update_scan(outcome)
        scan = outcome.scan
        if scan.success:
            n = len(scan.android_devices)
            self.usb_chip.update_badge(f"USB · {n} ANDROID", "info" if n else "muted")
        else:
            self.usb_chip.update_badge("USB · ERROR", "danger")
        self.status_scan.setText(f"{scan.message}   ·   last scan {scan.scanned_at[11:19]} UTC")
        if outcome.storage_error:
            self.status_scan.setText(self.status_scan.text() + "   ·   history not saved")

    def _on_refresh_failed(self, message: str) -> None:
        self.device_panel.set_busy(False)
        self.usb_chip.update_badge("USB · ERROR", "danger")
        self.status_scan.setText(f"Refresh failed: {message}")

    def _append_log(self, level: str, text: str) -> None:
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(LEVEL_COLORS.get(level, "#C9D4E0")))
        cursor = self.log_view.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(text + "\n", fmt)
        self.log_view.setTextCursor(cursor)
        self.log_view.ensureCursorVisible()

    def closeEvent(self, event: QCloseEvent) -> None:
        """Stop polling and detach the UI log handler before closing."""
        self._timer.stop()
        QThreadPool.globalInstance().waitForDone(5000)  # let a running scan finish
        import logging

        logging.getLogger("droidwerk").removeHandler(self._log_handler)
        super().closeEvent(event)
