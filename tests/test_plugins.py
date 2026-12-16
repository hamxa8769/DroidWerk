"""Plugin contract, plugin manager isolation, detection and operations."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from app.core.android_service import AndroidIdentity, AndroidService
from app.core.operation_manager import OperationManager
from app.core.plugin_manager import PluginManager, validate_plugin
from app.database.models import OperationStatus
from app.database.repositories import OperationRepository, PluginRepository
from plugins.base.interface import DevicePlugin, PluginMetadata, PluginResult
from tests.plugin_contract import assert_plugin_contract

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_PLUGINS = {
    "google",
    "samsung",
    "xiaomi",
    "motorola",
    "oneplus",
    "oppo_realme",
    "vivo",
    "tecno_infinix",
    "qualcomm",
    "mediatek",
    "unisoc",
    "samsung_exynos",
}
REQUIRED_METHODS = {
    "initialize",
    "get_supported_devices",
    "detect_device",
    "get_device_information",
    "check_compatibility",
    "get_supported_operations",
    "execute_supported_operation",
    "get_diagnostic_information",
    "shutdown",
}


@pytest.fixture
def manager(db) -> PluginManager:  # type: ignore[no-untyped-def]
    pm = PluginManager(ROOT / "plugins", PluginRepository(db))
    pm.load_all()
    return pm


def ident(**kw: object) -> AndroidIdentity:
    values: dict[str, object] = {"serial": "S1", "source": "adb", "state": "device"}
    values.update(kw)
    return AndroidIdentity(**values)  # type: ignore[arg-type]


# ---------------------------------------------------------------- interface
def test_interface_declares_every_required_method() -> None:
    assert set(DevicePlugin.__abstractmethods__) == REQUIRED_METHODS


def test_result_shape_matches_specification() -> None:
    data = PluginResult(
        True,
        "device_detection",
        "Device detected successfully",
        manufacturer="Samsung",
        model="Example",
    ).to_dict()
    for key in ("success", "manufacturer", "model", "operation", "message", "error"):
        assert key in data


# ---------------------------------------------------------------- bundled plugins
def test_all_bundled_plugins_load(manager: PluginManager) -> None:
    states = {s.folder: s for s in manager.states()}
    assert set(states) == EXPECTED_PLUGINS
    assert all(s.loaded for s in states.values()), {k: s.status for k, s in states.items()}


@pytest.mark.parametrize("name", sorted(EXPECTED_PLUGINS))
def test_bundled_plugin_contract(manager: PluginManager, name: str) -> None:
    plugin = next(p for p in manager.loaded() if p.metadata.name == name)
    assert_plugin_contract(plugin)


@pytest.mark.parametrize(
    ("identity", "expected"),
    [
        (ident(manufacturer="samsung", model="SM-G973F"), "samsung"),
        (ident(manufacturer="Xiaomi", brand="Redmi"), "xiaomi"),
        (ident(manufacturer="Google", model="Pixel 7"), "google"),
        (ident(manufacturer="TECNO MOBILE LIMITED"), "tecno_infinix"),
        (ident(manufacturer="realme"), "oppo_realme"),
        (ident(chipset="platform mt6765"), "mediatek"),
        (ident(chipset="Qualcomm SM8550"), "qualcomm"),
        (ident(chipset="platform ums512"), "unisoc"),
        (ident(chipset="platform exynos9820"), "samsung_exynos"),
    ],
)
def test_detection(manager: PluginManager, identity: AndroidIdentity, expected: str) -> None:
    names = {p.metadata.name for p, _ in manager.matching({"identity": identity})}
    assert expected in names


def test_usb_vendor_hint_detection(manager: PluginManager, device_factory) -> None:  # type: ignore[no-untyped-def]
    matches = manager.matching({"identity": None, "usb": device_factory(vid="04E8")})
    assert [(p.metadata.name, r.data["confidence"]) for p, r in matches] == [("samsung", "hint")]


def test_samsung_offers_no_fastboot_reboots(manager: PluginManager) -> None:
    samsung = next(p for p in manager.loaded() if p.metadata.name == "samsung")
    ops = samsung.get_supported_operations().data
    keys = {o["key"] for o in ops["supported"]}
    assert keys == {"reboot:system", "reboot:recovery"}
    assert any("download mode" in u["reason"] for u in ops["unsupported"])


def test_chipset_engines_refuse_low_level_operations(manager: PluginManager) -> None:
    for name in ("qualcomm", "mediatek", "unisoc", "samsung_exynos"):
        engine = next(p for p in manager.loaded() if p.metadata.name == name)
        assert engine.get_supported_operations().data["supported"] == []
        result = engine.execute_supported_operation("edl-flash", {})
        assert not result.success and result.error


def test_plugin_operation_runs_through_safety_workflow(manager: PluginManager, db) -> None:  # type: ignore[no-untyped-def]
    google = next(p for p in manager.loaded() if p.metadata.name == "google")
    ops = OperationManager(OperationRepository(db), lambda: AndroidService(None, None))
    pixel = ident(manufacturer="Google", model="Pixel 7")
    result = google.execute_supported_operation(
        "reboot:recovery",
        {"manager": ops, "identity": pixel, "dry_run": True, "confirm": lambda plan: True},
    )
    assert result.success and result.data["dry_run"] is True
    assert OperationRepository(db).recent()[0].operation_type == "dry-run:reboot:recovery"
    declined = google.execute_supported_operation(
        "reboot:recovery", {"manager": ops, "identity": pixel, "dry_run": True}
    )
    assert not declined.success and declined.error == OperationStatus.CANCELLED.value
    wrong = google.execute_supported_operation(
        "reboot:recovery",
        {"manager": ops, "identity": ident(manufacturer="samsung"), "confirm": lambda p: True},
    )
    assert not wrong.success and "another manufacturer" in wrong.message


# ---------------------------------------------------------------- isolation
GOOD = """
from plugins.base.interface import PluginMetadata
from plugins.base.manufacturer import ManufacturerPlugin

class P(ManufacturerPlugin):
    metadata = PluginMetadata(name="{name}", version="1.0.0", manufacturer="Test")
    brands = ("testbrand",)

PLUGIN = P()
"""


def _write(root: Path, name: str, source: str) -> None:
    (root / name).mkdir(parents=True)
    (root / name / "plugin.py").write_text(textwrap.dedent(source), encoding="utf-8")


def test_broken_plugins_are_isolated(tmp_path: Path, db) -> None:  # type: ignore[no-untyped-def]
    _write(tmp_path, "good", GOOD.format(name="good"))
    _write(tmp_path, "syntax", "def broken(:\n")
    _write(tmp_path, "crash", "raise RuntimeError('boom at import')\n")
    _write(tmp_path, "noplugin", "X = 1\n")
    _write(tmp_path, "badname", GOOD.format(name="other"))
    _write(tmp_path, "badversion", GOOD.format(name="badversion").replace('"1.0.0"', '"v1"'))
    _write(
        tmp_path,
        "badinit",
        GOOD.format(name="badinit")
        + textwrap.dedent("""
        def _init(self):
            raise ValueError("cannot init")
        P.initialize = _init
    """),
    )
    (tmp_path / "base").mkdir()
    (tmp_path / "_private").mkdir()
    pm = PluginManager(tmp_path, PluginRepository(db))
    states = {s.folder: s for s in pm.load_all()}
    assert states["good"].loaded
    assert states["syntax"].status.startswith("error: import failed (SyntaxError")
    assert "boom at import" in states["crash"].status
    assert states["noplugin"].status == "invalid: PLUGIN is not a DevicePlugin instance"
    assert "does not match folder" in states["badname"].status
    assert "not semantic" in states["badversion"].status
    assert "initialize raised ValueError" in states["badinit"].status
    assert "base" not in states and "_private" not in states
    assert [p.metadata.name for p in pm.loaded()] == ["good"]
    registry = {r.plugin_name: r.status for r in PluginRepository(db).all()}
    assert registry["good"] == "loaded" and registry["crash"].startswith("error")


def test_disable_is_persisted(tmp_path: Path, db) -> None:  # type: ignore[no-untyped-def]
    _write(tmp_path, "good", GOOD.format(name="good"))
    pm = PluginManager(tmp_path, PluginRepository(db))
    pm.load_all()
    assert pm.set_enabled("good", False).status == "disabled"
    fresh = PluginManager(tmp_path, PluginRepository(db))
    fresh.load_all()
    assert fresh.states()[0].status == "disabled" and fresh.loaded() == []
    assert fresh.set_enabled("good", True).loaded
    with pytest.raises(KeyError):
        fresh.set_enabled("missing", True)


def test_call_and_matching_contain_plugin_exceptions(tmp_path: Path, db) -> None:  # type: ignore[no-untyped-def]
    _write(
        tmp_path,
        "flaky",
        GOOD.format(name="flaky")
        + textwrap.dedent("""
        def _detect(self, ctx):
            raise KeyError("oops")
        P.detect_device = _detect
    """),
    )
    pm = PluginManager(tmp_path, PluginRepository(db))
    pm.load_all()
    assert pm.matching({"identity": None}) == []
    result = pm.call(pm.loaded()[0], "detect_device", {})
    assert not result.success and "KeyError" in (result.error or "")


def test_missing_plugin_folder(tmp_path: Path, db) -> None:  # type: ignore[no-untyped-def]
    pm = PluginManager(tmp_path / "nope", PluginRepository(db))
    assert pm.load_all() == [] and pm.loaded() == []


def test_validate_rejects_wrong_api_and_kind() -> None:
    class P(DevicePlugin):
        metadata = PluginMetadata("p", "1.0.0", api_version=2)

        def __getattribute__(self, name):  # type: ignore[no-untyped-def]
            return object.__getattribute__(self, name)

    for method in REQUIRED_METHODS:
        setattr(P, method, lambda self, *a: PluginResult(True, "x", "x"))
    P.__abstractmethods__ = frozenset()
    assert "plugin API 2" in (validate_plugin(P(), "p") or "")
    P.metadata = PluginMetadata("p", "1.0.0", kind="weird")
    assert "unknown kind" in (validate_plugin(P(), "p") or "")
