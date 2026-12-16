"""Application paths and user-adjustable settings.

Paths are derived from a single project root so the app, the tests and the tools all agree on
where data lives. Settings are persisted in the SQLite ``settings`` table through a
:class:`~app.database.repositories.SettingsRepository`, keeping configuration in one place.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")


@dataclass(frozen=True)
class AppPaths:
    """Filesystem locations used by the application."""

    root: Path
    data_dir: Path
    firmware_dir: Path
    drivers_dir: Path
    reports_dir: Path
    logs_dir: Path
    database_file: Path
    assets_dir: Path

    @classmethod
    def from_root(cls, root: Path, assets_dir: Path | None = None) -> AppPaths:
        """Build the standard layout below ``root`` (assets may live elsewhere when packaged)."""
        root = root.resolve()
        data = root / "data"
        return cls(
            root=root,
            data_dir=data,
            firmware_dir=data / "firmware",
            drivers_dir=data / "drivers",
            reports_dir=data / "reports",
            logs_dir=root / "logs",
            database_file=data / "droidwerk.db",
            assets_dir=assets_dir or root / "assets",
        )

    def ensure(self) -> None:
        """Create every writable directory if it does not exist yet."""
        for directory in (
            self.data_dir,
            self.firmware_dir,
            self.drivers_dir,
            self.reports_dir,
            self.logs_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


class SettingsStore(Protocol):
    """Key/value persistence used by :class:`Settings` (implemented by SettingsRepository)."""

    def get(self, key: str) -> str | None:
        """Return the stored string for ``key`` or ``None``."""
        ...

    def set(self, key: str, value: str) -> None:
        """Persist ``value`` under ``key``."""
        ...


@dataclass
class Settings:
    """Typed view of persisted user settings with safe defaults.

    Attributes:
        dry_run: When true, device operations are simulated only. Defaults to ``True`` so a
            fresh install can never perform a real device operation by accident.
        usb_poll_interval_ms: How often the device list refreshes automatically.
        auto_refresh: Whether the USB device list refreshes on a timer.
        log_level: Minimum level written to the log file and log view.
        platform_tools_dir: Folder containing adb/fastboot. Empty means "search automatically".
        check_updates_on_start: Look for a newer GitHub release when the app starts.
        include_prereleases: Offer pre-release versions too.
        update_repository: GitHub ``owner/name`` that publishes releases.
    """

    dry_run: bool = True
    usb_poll_interval_ms: int = 3000
    auto_refresh: bool = True
    log_level: str = "INFO"
    platform_tools_dir: str = ""
    check_updates_on_start: bool = True
    include_prereleases: bool = False
    update_repository: str = "hamxa8769/DroidWerk"
    _store: SettingsStore | None = field(default=None, repr=False, compare=False)

    MIN_POLL_MS = 1000
    MAX_POLL_MS = 60000

    @classmethod
    def load(cls, store: SettingsStore) -> Settings:
        """Read settings from ``store``, falling back to defaults for missing or bad values."""
        settings = cls(_store=store)
        raw_dry = store.get("dry_run")
        if raw_dry is not None:
            settings.dry_run = raw_dry == "1"
        raw_auto = store.get("auto_refresh")
        if raw_auto is not None:
            settings.auto_refresh = raw_auto == "1"
        raw_poll = store.get("usb_poll_interval_ms")
        if raw_poll is not None and raw_poll.isdigit():
            settings.usb_poll_interval_ms = cls._clamp_poll(int(raw_poll))
        raw_level = store.get("log_level")
        if raw_level in LOG_LEVELS:
            settings.log_level = raw_level
        raw_tools = store.get("platform_tools_dir")
        if raw_tools is not None:
            settings.platform_tools_dir = raw_tools
        for key in ("check_updates_on_start", "include_prereleases"):
            raw = store.get(key)
            if raw is not None:
                setattr(settings, key, raw == "1")
        raw_repo = store.get("update_repository")
        if raw_repo and raw_repo.count("/") == 1:
            settings.update_repository = raw_repo
        return settings

    @classmethod
    def _clamp_poll(cls, value: int) -> int:
        return max(cls.MIN_POLL_MS, min(cls.MAX_POLL_MS, value))

    def save(self) -> None:
        """Persist the current values. Raises ``RuntimeError`` if no store is attached."""
        if self._store is None:
            raise RuntimeError("Settings has no backing store")
        if self.log_level not in LOG_LEVELS:
            raise ValueError(f"Unsupported log level: {self.log_level!r}")
        self.usb_poll_interval_ms = self._clamp_poll(self.usb_poll_interval_ms)
        self._store.set("dry_run", "1" if self.dry_run else "0")
        self._store.set("auto_refresh", "1" if self.auto_refresh else "0")
        self._store.set("usb_poll_interval_ms", str(self.usb_poll_interval_ms))
        self._store.set("log_level", self.log_level)
        self._store.set("platform_tools_dir", self.platform_tools_dir.strip())
        self._store.set("check_updates_on_start", "1" if self.check_updates_on_start else "0")
        self._store.set("include_prereleases", "1" if self.include_prereleases else "0")
        if self.update_repository.strip().count("/") != 1:
            raise ValueError("Update repository must look like owner/name")
        self._store.set("update_repository", self.update_repository.strip())
