"""Composition root: builds and wires every service (manual dependency injection).

``build_context`` is the only place that chooses concrete implementations. Tests pass a mock
USB backend and an in-memory database. The real app uses the platform defaults.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import plugins
from app.communication.connection_monitor import ConnectionMonitor
from app.communication.ios_manager import AppleService, locate_idevice_tools
from app.communication.platform_tools import PlatformTools, PlatformToolsLocator
from app.communication.process import CommandRunner
from app.communication.scrcpy_manager import ScrcpyLauncher, locate_scrcpy
from app.communication.usb_manager import UsbBackend, UsbManager, default_backend
from app.core.android_service import AndroidService
from app.core.backup_manager import BackupError, BackupManager
from app.core.cancellation import CancelToken, ProgressCallback
from app.core.configuration import AppPaths, Settings
from app.core.device_manager import DeviceManager
from app.core.logging_config import configure_logging, get_logger
from app.core.operation_manager import OperationManager
from app.core.plugin_manager import PluginManager
from app.core.tools_installer import ToolsInstaller
from app.core.updater import Updater
from app.database.database import Database, DatabaseError
from app.database.repositories import (
    DeviceRepository,
    DiagnosticRepository,
    FirmwareRepository,
    OperationRepository,
    PluginRepository,
    SettingsRepository,
)
from app.diagnostics.boot_diagnostics import BootMonitor
from app.diagnostics.report_generator import ReportGenerator
from app.diagnostics.service import DiagnosticsService
from app.firmware.firmware_manager import FirmwareManager
from app.firmware.pixel_catalog import PixelCatalog
from app.recovery.restore_point import RestorePointManager

log = get_logger("app")

#: Plugins ship with the code, independent of the data root.
BUNDLED_PLUGINS_DIR = Path(plugins.__file__).resolve().parent


@dataclass
class AppContext:
    """Every long-lived service, created once at start-up."""

    paths: AppPaths
    settings: Settings
    database: Database
    devices: DeviceRepository
    firmware: FirmwareRepository
    operations: OperationRepository
    diagnostics: DiagnosticRepository
    plugins: PluginRepository
    settings_repo: SettingsRepository
    usb: UsbManager
    monitor: ConnectionMonitor
    device_manager: DeviceManager
    apple_service: AppleService
    tools_locator: PlatformToolsLocator
    tools: PlatformTools
    tools_installer: ToolsInstaller
    scrcpy: ScrcpyLauncher
    firmware_manager: FirmwareManager
    pixel_catalog: PixelCatalog
    restore_points: RestorePointManager
    diagnostics_service: DiagnosticsService
    report_generator: ReportGenerator
    operation_manager: OperationManager
    plugin_manager: PluginManager
    backup_manager: BackupManager
    updater: Updater
    startup_messages: list[str]
    tool_runner: CommandRunner | None = None

    def rebuild_updater(self) -> Updater:
        """Point the updater at the repository currently in settings."""
        self.updater = Updater(self.paths.data_dir / "updates", self.settings.update_repository)
        return self.updater

    def reload_platform_tools(self) -> PlatformTools:
        """Locate adb/fastboot again (after the folder setting changes) and rewire services."""
        self.tools = self.tools_locator.locate(self.settings.platform_tools_dir)
        self.device_manager.set_android_service(_android_service(self.tools, self.tool_runner))
        return self.tools

    def install_platform_tools(
        self,
        progress: ProgressCallback | None = None,
        cancel: CancelToken | None = None,
    ) -> PlatformTools:
        """Download Google's platform-tools into the data folder and use them.

        Clears any custom folder setting so the freshly installed copy (in
        ``data/platform-tools``) is the one that is found.

        Raises:
            app.core.tools_installer.ToolsInstallError: on download, checksum or extract failure.
        """
        self.tools_installer.install(progress=progress, cancel=cancel)
        if self.settings.platform_tools_dir.strip():
            self.settings.platform_tools_dir = ""
            try:
                self.settings.save()
            except (DatabaseError, ValueError) as exc:
                log.warning(
                    "Could not clear tools folder setting", extra={"ctx": {"error": str(exc)}}
                )
        return self.reload_platform_tools()

    def apply_log_level(self) -> None:
        """Push the current ``settings.log_level`` to the logger tree."""
        logging.getLogger("droidwerk").setLevel(self.settings.log_level)

    def shutdown(self) -> None:
        """Release resources. Safe to call more than once."""
        self.plugin_manager.shutdown_all()
        self.database.close()
        log.info("DroidWerk stopped")


def _android_service(tools: PlatformTools, runner: CommandRunner | None) -> AndroidService | None:
    if not (tools.adb or tools.fastboot):
        return None
    return AndroidService.from_tools(tools, runner=runner)


def build_context(
    root: Path,
    usb_backend: UsbBackend | None = None,
    database_path: Path | str | None = None,
    console_logging: bool = True,
    tools_locator: PlatformToolsLocator | None = None,
    tool_runner: CommandRunner | None = None,
    plugins_dir: Path | None = None,
    assets_dir: Path | None = None,
    apple_service: AppleService | None = None,
) -> AppContext:
    """Create directories, logging, database and services.

    Args:
        root: Project/data root (normally the folder containing ``main.py``).
        usb_backend: Override the discovery backend (tests, demos).
        database_path: Override the SQLite location (``":memory:"`` for tests).
        console_logging: Also log to stderr.
        tools_locator: Override how adb/fastboot are found (tests, demos).
        tool_runner: Override the process runner for adb/fastboot (tests, demos).
        plugins_dir: Override the plugin folder (tests).
        assets_dir: Where bundled assets live (differs from ``root`` in the packaged app).
        apple_service: Override the iOS service (tests, demos). Defaults to libimobiledevice.

    Raises:
        app.database.database.DatabaseError: if the database cannot be opened.
    """
    paths = AppPaths.from_root(root, assets_dir)
    paths.ensure()
    configure_logging(paths.logs_dir, console=console_logging)

    backup_manager = BackupManager(paths)
    startup_messages: list[str] = []
    if database_path is None:
        try:
            restored = backup_manager.apply_pending_restore()
        except BackupError as exc:
            log.warning("Restore skipped", extra={"ctx": {"error": str(exc)}})
            startup_messages.append(str(exc))
        else:
            if restored:
                startup_messages.append(restored)

    database = Database(database_path if database_path is not None else paths.database_file)
    database.open()

    settings_repo = SettingsRepository(database)
    settings = Settings.load(settings_repo)
    logging.getLogger("droidwerk").setLevel(settings.log_level)

    usb = UsbManager(usb_backend or default_backend())
    monitor = ConnectionMonitor(usb)
    devices = DeviceRepository(database)
    firmware_repo = FirmwareRepository(database)
    operations_repo = OperationRepository(database)
    diagnostics_repo = DiagnosticRepository(database)
    locator = tools_locator or PlatformToolsLocator(paths.root)
    tools = locator.locate(settings.platform_tools_dir)
    apple = apple_service or AppleService(locate_idevice_tools(), runner=tool_runner)
    device_manager = DeviceManager(monitor, devices, _android_service(tools, tool_runner), apple)
    plugin_repo = PluginRepository(database)
    plugin_manager = PluginManager(plugins_dir or BUNDLED_PLUGINS_DIR, plugin_repo)
    plugin_manager.load_all()

    ctx = AppContext(
        paths=paths,
        settings=settings,
        database=database,
        devices=devices,
        firmware=firmware_repo,
        operations=operations_repo,
        diagnostics=diagnostics_repo,
        plugins=plugin_repo,
        settings_repo=settings_repo,
        usb=usb,
        monitor=monitor,
        device_manager=device_manager,
        apple_service=apple,
        tools_locator=locator,
        tools=tools,
        tools_installer=ToolsInstaller(paths.data_dir),
        scrcpy=ScrcpyLauncher(
            locate_scrcpy(
                settings.platform_tools_dir, extra_dirs=(paths.data_dir / "platform-tools",)
            )
        ),
        firmware_manager=FirmwareManager(paths.firmware_dir, firmware_repo),
        pixel_catalog=PixelCatalog(),
        restore_points=RestorePointManager(paths.data_dir / "restore-points"),
        diagnostics_service=DiagnosticsService(BootMonitor()),
        report_generator=ReportGenerator(paths.reports_dir, diagnostics_repo),
        operation_manager=OperationManager(operations_repo, lambda: device_manager.android),
        plugin_manager=plugin_manager,
        backup_manager=backup_manager,
        updater=Updater(paths.data_dir / "updates", settings.update_repository),
        startup_messages=startup_messages,
        tool_runner=tool_runner,
    )
    log.info(
        "DroidWerk started",
        extra={
            "ctx": {
                "usb_backend": usb.backend_name,
                "platform_tools": tools.summary(),
                "dry_run": settings.dry_run,
            }
        },
    )
    return ctx
