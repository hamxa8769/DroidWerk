"""Plugin discovery, metadata validation, registry and error isolation.

Each folder ``plugins/<name>/`` containing ``plugin.py`` with a module-level ``PLUGIN`` is
loaded from its file path in isolation. A plugin that fails to import, has invalid metadata,
raises during ``initialize()`` or is disabled is recorded with a clear status and skipped. It
never stops other plugins or the application from loading.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

from app.core.logging_config import get_logger
from app.database.database import DatabaseError
from app.database.repositories import PluginRepository
from plugins.base.interface import PLUGIN_API_VERSION, PLUGIN_KINDS, DevicePlugin, PluginResult

log = get_logger("plugins")

_SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")


@dataclass(frozen=True)
class PluginState:
    """Load result for one plugin folder."""

    folder: str
    status: str  # "loaded", "disabled", "invalid: …", "error: …"
    plugin: DevicePlugin | None = None
    version: str = "?"
    kind: str = "?"
    description: str = ""

    @property
    def loaded(self) -> bool:
        """True when the plugin is active."""
        return self.status == "loaded" and self.plugin is not None


def validate_plugin(obj: object, folder: str) -> str | None:
    """Return a problem description, or ``None`` if ``obj`` is a valid plugin."""
    if not isinstance(obj, DevicePlugin):
        return "PLUGIN is not a DevicePlugin instance"
    meta = getattr(obj, "metadata", None)
    if meta is None:
        return "missing metadata"
    if meta.name != folder:
        return f"metadata name {meta.name!r} does not match folder {folder!r}"
    if not _SEMVER.match(meta.version):
        return f"version {meta.version!r} is not semantic (x.y.z)"
    if meta.api_version != PLUGIN_API_VERSION:
        return f"plugin API {meta.api_version} is not supported (core: {PLUGIN_API_VERSION})"
    if meta.kind not in PLUGIN_KINDS:
        return f"unknown kind {meta.kind!r}"
    return None


class PluginManager:
    """Load plugins from a folder and keep the registry table in sync.

    Args:
        plugins_dir: Folder whose sub-folders contain ``plugin.py``.
        repository: SQLite plugin registry (stores enabled flags, versions and status).
    """

    def __init__(self, plugins_dir: Path, repository: PluginRepository) -> None:
        self._dir = plugins_dir
        self._repo = repository
        self._states: dict[str, PluginState] = {}

    # ------------------------------------------------------------------ loading
    def discover(self) -> list[str]:
        """Plugin folder names (sorted), ignoring ``base`` and private folders."""
        if not self._dir.is_dir():
            return []
        return sorted(
            p.name
            for p in self._dir.iterdir()
            if p.is_dir()
            and not p.name.startswith(("_", "."))
            and p.name != "base"
            and (p / "plugin.py").is_file()
        )

    def load_all(self) -> list[PluginState]:
        """(Re)load every plugin. Never raises."""
        self.shutdown_all()
        enabled = {r.plugin_name: r.enabled for r in self._safe_records()}
        self._states = {}
        for folder in self.discover():
            state = self._load_one(folder, enabled.get(folder, True))
            self._states[folder] = state
            self._record(state, enabled.get(folder, True))
        loaded = sum(1 for s in self._states.values() if s.loaded)
        log.info("Plugins loaded", extra={"ctx": {"loaded": loaded, "total": len(self._states)}})
        return list(self._states.values())

    def _load_one(self, folder: str, enabled: bool) -> PluginState:
        try:
            module = self._import(folder)
            obj = getattr(module, "PLUGIN", None)
        except Exception as exc:  # isolate import-time failures of any kind
            log.warning(
                "Plugin import failed", extra={"ctx": {"plugin": folder, "error": str(exc)}}
            )
            return PluginState(folder, f"error: import failed ({type(exc).__name__}: {exc})")
        problem = validate_plugin(obj, folder)
        if problem is not None:
            return PluginState(folder, f"invalid: {problem}")
        assert isinstance(obj, DevicePlugin)
        meta = obj.metadata
        version, kind, description = meta.version, meta.kind, meta.description
        if not enabled:
            return PluginState(folder, "disabled", None, version, kind, description)
        try:
            result = obj.initialize()
        except Exception as exc:
            return PluginState(
                folder,
                f"error: initialize raised {type(exc).__name__}: {exc}",
                None,
                version,
                kind,
                description,
            )
        if not isinstance(result, PluginResult) or not result.success:
            reason = result.error if isinstance(result, PluginResult) else "bad return value"
            return PluginState(
                folder, f"error: initialize failed ({reason})", None, version, kind, description
            )
        return PluginState(folder, "loaded", obj, version, kind, description)

    def _import(self, folder: str) -> ModuleType:
        path = self._dir / folder / "plugin.py"
        name = f"droidwerk_plugin_{folder}"
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(name, None)
            raise
        return module

    # ------------------------------------------------------------------ registry
    def _safe_records(self) -> list[Any]:
        try:
            return self._repo.all()
        except DatabaseError:
            return []

    def _record(self, state: PluginState, enabled: bool) -> None:
        try:
            self._repo.upsert(state.folder, state.version, state.status, enabled)
        except DatabaseError as exc:
            log.error("Cannot record plugin", extra={"ctx": {"error": str(exc)}})

    def set_enabled(self, folder: str, enabled: bool) -> PluginState:
        """Enable or disable a plugin, persist it and reload that plugin."""
        if folder not in self._states:
            raise KeyError(folder)
        old = self._states[folder]
        if old.plugin is not None:
            self._shutdown(old)
        state = self._load_one(folder, enabled)
        self._states[folder] = state
        self._record(state, enabled)
        return state

    # ------------------------------------------------------------------ queries
    def states(self) -> list[PluginState]:
        """Every discovered plugin, in folder order."""
        return [self._states[k] for k in sorted(self._states)]

    def loaded(self) -> list[DevicePlugin]:
        """Active plugin instances."""
        return [s.plugin for s in self.states() if s.loaded and s.plugin is not None]

    def matching(self, context: dict[str, Any]) -> list[tuple[DevicePlugin, PluginResult]]:
        """Plugins whose ``detect_device`` accepts the context (isolated per plugin)."""
        matches = []
        for plugin in self.loaded():
            try:
                result = plugin.detect_device(context)
            except Exception as exc:
                log.warning(
                    "Plugin detect failed",
                    extra={"ctx": {"plugin": plugin.metadata.name, "error": str(exc)}},
                )
                continue
            if result.success:
                matches.append((plugin, result))
        return matches

    def call(self, plugin: DevicePlugin, method: str, *args: Any) -> PluginResult:
        """Call a plugin method, converting any exception into a failed result."""
        try:
            result = getattr(plugin, method)(*args)
        except Exception as exc:
            return PluginResult(False, method, "Plugin error", error=f"{type(exc).__name__}: {exc}")
        if not isinstance(result, PluginResult):
            return PluginResult(False, method, "Plugin error", error="Invalid return value")
        return result

    def _shutdown(self, state: PluginState) -> None:
        if state.plugin is not None:
            self.call(state.plugin, "shutdown")

    def shutdown_all(self) -> None:
        """Shut down every loaded plugin."""
        for state in self._states.values():
            self._shutdown(state)
