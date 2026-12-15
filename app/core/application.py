"""Composition root: builds and wires every service (manual dependency injection).

``build_context`` is the only place that chooses concrete implementations. Tests pass a mock
USB backend and an in-memory database. The real app uses the platform defaults.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from app.communication.connection_monitor import ConnectionMonitor
from app.communication.usb_manager import UsbBackend, UsbManager, default_backend
from app.core.configuration import AppPaths, Settings
from app.core.device_manager import DeviceManager
from app.core.logging_config import configure_logging, get_logger
from app.database.database import Database
from app.database.repositories import (
    DeviceRepository,
    DiagnosticRepository,
    FirmwareRepository,
    OperationRepository,
    PluginRepository,
    SettingsRepository,
)

log = get_logger("app")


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

    def apply_log_level(self) -> None:
        """Push the current ``settings.log_level`` to the logger tree."""
        logging.getLogger("droidwerk").setLevel(self.settings.log_level)

    def shutdown(self) -> None:
        """Release resources. Safe to call more than once."""
        self.database.close()
        log.info("DroidWerk stopped")


def build_context(
    root: Path,
    usb_backend: UsbBackend | None = None,
    database_path: Path | str | None = None,
    console_logging: bool = True,
) -> AppContext:
    """Create directories, logging, database and services.

    Args:
        root: Project/data root (normally the folder containing ``main.py``).
        usb_backend: Override the discovery backend (tests, demos).
        database_path: Override the SQLite location (``":memory:"`` for tests).
        console_logging: Also log to stderr.

    Raises:
        app.database.database.DatabaseError: if the database cannot be opened.
    """
    paths = AppPaths.from_root(root)
    paths.ensure()
    configure_logging(paths.logs_dir, console=console_logging)

    database = Database(database_path if database_path is not None else paths.database_file)
    database.open()

    settings_repo = SettingsRepository(database)
    settings = Settings.load(settings_repo)
    logging.getLogger("droidwerk").setLevel(settings.log_level)

    usb = UsbManager(usb_backend or default_backend())
    monitor = ConnectionMonitor(usb)
    devices = DeviceRepository(database)

    ctx = AppContext(
        paths=paths,
        settings=settings,
        database=database,
        devices=devices,
        firmware=FirmwareRepository(database),
        operations=OperationRepository(database),
        diagnostics=DiagnosticRepository(database),
        plugins=PluginRepository(database),
        settings_repo=settings_repo,
        usb=usb,
        monitor=monitor,
        device_manager=DeviceManager(monitor, devices),
    )
    log.info(
        "DroidWerk started",
        extra={"ctx": {"usb_backend": usb.backend_name, "dry_run": settings.dry_run}},
    )
    return ctx
