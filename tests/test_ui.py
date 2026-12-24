"""Offscreen smoke tests for the main window and pages."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from app.communication.usb_manager import MockUsbBackend, UsbBackendError
from app.core.application import AppContext, build_context
from app.ui.main_window import NAVIGATION, MainWindow
from app.ui.theme import stylesheet
from app.ui.widgets import Badge, PulseIndicator

pytestmark = pytest.mark.ui


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(stylesheet())
    return app  # type: ignore[return-value]


def _ctx(tmp_path: Path, backend: MockUsbBackend) -> AppContext:
    from app.communication.platform_tools import PlatformToolsLocator

    return build_context(
        tmp_path,
        usb_backend=backend,
        database_path=":memory:",
        console_logging=False,
        tools_locator=PlatformToolsLocator(tmp_path, env={}, which=lambda _n: None),
    )


@pytest.fixture
def window(qapp, tmp_path, device_factory) -> Iterator[MainWindow]:  # type: ignore[no-untyped-def]
    ctx = _ctx(tmp_path, MockUsbBackend([device_factory()]))
    win = MainWindow(ctx)
    yield win
    win.close()
    ctx.shutdown()


def test_every_navigation_entry_has_a_page(window: MainWindow) -> None:
    for key, *_ in NAVIGATION:
        window.show_page(key)
        assert window.current_page_key() == key


def test_refresh_populates_dashboard_and_device_table(window: MainWindow) -> None:
    outcome = window._ctx.device_manager.refresh()
    window._on_refresh_finished(outcome)
    assert window.device_panel.table.rowCount() == 1
    assert window.dashboard.hero.pulse.state == "connected"
    assert window.dashboard.cards["manufacturer"].value_text() == "Samsung"
    assert window.dashboard.cards["model"].value_text() == "Needs ADB"


def test_failed_scan_is_shown_as_error(qapp, tmp_path) -> None:  # type: ignore[no-untyped-def]
    ctx = _ctx(tmp_path, MockUsbBackend(UsbBackendError("PowerShell was not found")))
    win = MainWindow(ctx)
    win._on_refresh_finished(ctx.device_manager.refresh())
    assert win.dashboard.hero.pulse.state == "error"
    assert win.device_panel.status_badge.tone() == "danger"
    assert "PowerShell was not found" in win.device_panel.empty_label.text()
    win.close()
    ctx.shutdown()


def test_android_filter(window: MainWindow, device_factory) -> None:  # type: ignore[no-untyped-def]
    mouse = device_factory(vid="046D", pid="C52B", instance="6&M&0&1", name="Mouse")
    window._ctx.monitor._usb._backend.queue([device_factory(), mouse])  # type: ignore[attr-defined]
    window._ctx.device_manager.refresh()
    window._on_refresh_finished(window._ctx.device_manager.refresh())
    assert window.device_panel.table.rowCount() == 1
    window.device_panel.android_only.setChecked(False)
    assert window.device_panel.table.rowCount() == 2


def test_settings_save_updates_timer(window: MainWindow) -> None:
    panel = window.settings_panel
    panel.poll.setValue(7)
    panel.auto_refresh.setChecked(False)
    panel.save()
    assert window._timer.interval() == 7000
    assert not window._timer.isActive()
    assert panel.status.text() == "Saved."


def test_dry_run_defaults_on_and_needs_confirmation_to_disable(window: MainWindow) -> None:
    panel = window.settings_panel
    assert panel.dry_run.isChecked()
    panel._confirm_live = lambda: False  # type: ignore[method-assign]
    panel.dry_run.setChecked(False)
    panel.save()
    assert window._ctx.settings.dry_run is True
    assert panel.dry_run.isChecked()
    panel._confirm_live = lambda: True  # type: ignore[method-assign]
    panel.dry_run.setChecked(False)
    panel.save()
    assert window._ctx.settings.dry_run is False
    assert "LIVE" in window.recovery_panel.mode_badge.text()


def test_widgets_validate_inputs(qapp) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError):
        Badge("x", "rainbow")
    with pytest.raises(ValueError):
        PulseIndicator().set_state("dancing")


def test_missing_platform_tools_are_explained(window: MainWindow) -> None:
    window._on_refresh_finished(window._ctx.device_manager.refresh())
    assert window.tools_chip.text() == "ADB · NOT FOUND"
    assert "Platform-Tools" in window.device_panel.android_hint.text()
    assert window.dashboard.cards["model"].value_text() == "Needs ADB"


def test_demo_identity_is_shown(qapp, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from app.core.demo import demo_context_kwargs

    ctx = build_context(
        tmp_path, database_path=":memory:", console_logging=False, **demo_context_kwargs()
    )
    win = MainWindow(ctx)
    win._on_refresh_finished(ctx.device_manager.refresh())
    assert win.device_panel.android_table.rowCount() == 3
    assert win.dashboard.hero.title.text() == "Demo Phone X1"
    assert win.dashboard.cards["model"].value_text() == "Demo Phone X1"
    assert win.dashboard.cards["android"].value_text() == "Android 14"
    assert win.tools_chip.text() == "ADB 35.0.2"
    win.device_panel.android_table.selectRow(0)
    assert "Identifier: <serial:" in win.device_panel.details_text.text()
    assert "DEMO0000SERIAL01" not in win.device_panel.details_text.text()
    win.close()
    ctx.shutdown()


def test_settings_detect_tools_uses_folder(window: MainWindow, tmp_path) -> None:  # type: ignore[no-untyped-def]
    window.settings_panel.tools_dir.setText(str(tmp_path / "nowhere"))
    window.settings_panel.detect_tools()
    assert window._ctx.settings.platform_tools_dir == str(tmp_path / "nowhere")
    assert "not found" in window.settings_panel.tools_status.text()


def test_firmware_panel_lists_and_checks_compatibility(window: MainWindow, tmp_path) -> None:  # type: ignore[no-untyped-def]
    import zipfile

    from app.core.android_service import AndroidIdentity
    from app.firmware.firmware_manager import ImportRequest

    pkg = tmp_path / "ota.zip"
    with zipfile.ZipFile(pkg, "w") as zf:
        zf.writestr("META-INF/com/android/metadata", "pre-device=panther\npost-timestamp=5\n")
    window._ctx.firmware_manager.import_package(ImportRequest(pkg, "official"))
    panel = window.firmware_panel
    panel.reload()
    assert panel.table.rowCount() == 1
    assert panel.count_badge.text() == "1 PACKAGE"
    panel.table.selectRow(0)
    assert panel.compat_badge.tone() == "warning"  # no device -> unknown
    panel.set_active(AndroidIdentity(serial="S1", source="adb", state="device", codename="cheetah"))
    assert panel.compat_badge.tone() == "danger"  # codename mismatch


def test_import_dialog_requires_source_and_attestation(qapp, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from PySide6.QtWidgets import QDialogButtonBox

    from app.ui.firmware_panel import ImportDialog

    pkg = tmp_path / "x.img"
    pkg.write_bytes(b"\x00")
    dialog = ImportDialog()
    ok = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
    dialog.path_edit.setText(str(pkg))
    assert not ok.isEnabled()
    dialog.source_edit.setText("official site")
    assert not ok.isEnabled()
    dialog.trusted.setChecked(True)
    assert ok.isEnabled()
    assert dialog.request().source == "official site"


def test_diagnostics_panel_runs_and_writes_report(qapp, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from app.core.demo import demo_context_kwargs

    ctx = build_context(
        tmp_path, database_path=":memory:", console_logging=False, **demo_context_kwargs()
    )
    win = MainWindow(ctx)
    win._on_refresh_finished(ctx.device_manager.refresh())
    result = win.diagnostics_panel.run_diagnosis()
    assert result is not None and result.findings
    assert win.diagnostics_panel.findings_box.count() == len(result.findings)
    path = win.diagnostics_panel.generate_report()
    assert path is not None and path.is_file()
    assert "DEMO0000SERIAL01" not in path.read_text(encoding="utf-8")
    win.close()
    ctx.shutdown()


def test_recovery_panel_dry_run_reboot(qapp, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from app.core.demo import demo_context_kwargs
    from app.recovery.operations import RebootOperation

    ctx = build_context(
        tmp_path, database_path=":memory:", console_logging=False, **demo_context_kwargs()
    )
    win = MainWindow(ctx)
    win._on_refresh_finished(ctx.device_manager.refresh())
    panel = win.recovery_panel
    assert win.device_combo.count() == 3
    assert panel.selected_identity() is not None
    assert panel.guide_combo.currentData() == "generic" or panel.guide_text.text()
    outcome = ctx.operation_manager.run(
        RebootOperation("recovery"), panel.build_context({"owner": True}), confirm=lambda p: True
    )
    assert outcome.succeeded and outcome.dry_run
    assert ctx.operations.recent()[0].operation_type == "dry-run:reboot:recovery"
    win.close()
    ctx.shutdown()


def test_confirm_dialog_blocks_failed_checks(qapp) -> None:  # type: ignore[no-untyped-def]
    from PySide6.QtWidgets import QDialogButtonBox

    from app.core.operation_manager import OperationPlan, Step, StepResult, StepState
    from app.recovery.operations import RebootOperation
    from app.ui.recovery_panel import ConfirmDialog

    ok_plan = OperationPlan(
        "Reboot",
        "Demo",
        ("adb reboot recovery",),
        "None",
        True,
        (StepResult(Step.IDENTIFY, StepState.PASSED, "ok"),),
    )
    dialog = ConfirmDialog(ok_plan, RebootOperation("recovery"), "80 %")
    button = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
    assert not button.isEnabled()
    dialog.boxes["owner"].setChecked(True)
    assert button.isEnabled()
    bad_plan = OperationPlan(
        "Reboot",
        "Demo",
        (),
        "None",
        True,
        (StepResult(Step.VERIFY_CONNECTION, StepState.FAILED, "offline"),),
    )
    dialog = ConfirmDialog(bad_plan, RebootOperation("recovery"), "?")
    dialog.boxes["owner"].setChecked(True)
    assert not dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled()


def test_confirm_dialog_requires_typed_model(qapp) -> None:  # type: ignore[no-untyped-def]
    from PySide6.QtWidgets import QDialogButtonBox

    from app.core.operation_manager import OperationPlan, Step, StepResult, StepState
    from app.recovery.operations import OtaSideloadPlan
    from app.ui.recovery_panel import ConfirmDialog

    plan = OperationPlan(
        "OTA sideload plan (dry run)",
        "Pixel 7",
        ("adb sideload ota.zip",),
        "Keeps data; back up first.",
        True,
        (StepResult(Step.IDENTIFY, StepState.PASSED, "ok"),),
    )
    dialog = ConfirmDialog(
        plan, OtaSideloadPlan(), "80 %", require_model="Pixel 7", backup_note="restore point saved"
    )
    ok = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
    dialog.boxes["owner"].setChecked(True)
    assert not ok.isEnabled()  # model not typed yet
    dialog.model_field.setText("wrong")  # type: ignore[union-attr]
    assert not ok.isEnabled()
    dialog.model_field.setText("pixel 7")  # type: ignore[union-attr]
    assert ok.isEnabled()  # case-insensitive match


def test_plugin_panel_lists_and_toggles(window: MainWindow) -> None:
    panel = window.plugin_panel
    assert panel.table.rowCount() == 12
    assert panel.summary.text() == "12/12 LOADED"
    panel.table.selectRow(0)
    first = panel.selected_state()
    assert first is not None and first.loaded
    assert "Supported operations" in panel.details.text() or "guidance" in panel.details.text()
    panel.toggle_selected()
    assert panel.selected_state().status == "disabled"  # type: ignore[union-attr]
    panel.toggle_selected()
    assert panel.selected_state().loaded  # type: ignore[union-attr]


def test_tools_panel_matches_brand_and_routes_operation(window: MainWindow) -> None:
    from app.core.android_service import AndroidIdentity

    pixel = AndroidIdentity(
        serial="S9",
        source="adb",
        state="device",
        manufacturer="Google",
        model="Pixel 7",
        chipset="Google GS201",
    )
    started = []
    window.recovery_panel.start_operation = lambda op: started.append(op)  # type: ignore[method-assign]
    window.active.set_identities((pixel,))
    names = [s.folder for s, _ in window.tools_panel.matched_states()]
    assert names == ["google"]
    assert window.tools_panel.cards.count() == 1
    window._run_from_tools(object(), pixel)
    assert window.current_page_key() == "recovery" and len(started) == 1


def test_settings_backup_buttons(window: MainWindow, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from app.core.backup_manager import BackupManager
    from app.core.configuration import AppPaths
    from app.database.database import Database

    # The fixture uses an in-memory DB; point backups at a file DB for this test.
    paths = AppPaths.from_root(tmp_path / "ws")
    paths.ensure()
    db = Database(paths.database_file)
    db.open()
    window._ctx.backup_manager = BackupManager(paths)
    window._ctx.database = db
    panel = window.settings_panel
    panel.create_backup()
    assert panel.backup_list.count() == 1
    panel.backup_list.setCurrentRow(0)
    panel.verify_backup()
    assert "verified" in panel.backup_status.text()
    db.close()


def test_auto_diagnosis_updates_dashboard(window: MainWindow) -> None:
    window._on_refresh_finished(window._ctx.device_manager.refresh())
    card = window.dashboard.cards["diagnostics"]
    assert "finding" in card.value_text()


def test_firmware_search_filters(window: MainWindow, tmp_path) -> None:  # type: ignore[no-untyped-def]
    import zipfile

    from app.firmware.firmware_manager import ImportRequest

    for device in ("panther", "cheetah"):
        pkg = tmp_path / f"{device}.zip"
        with zipfile.ZipFile(pkg, "w") as zf:
            zf.writestr("META-INF/com/android/metadata", f"pre-device={device}\n")
        window._ctx.firmware_manager.import_package(ImportRequest(pkg, "official"))
    panel = window.firmware_panel
    panel.reload()
    assert panel.table.rowCount() == 2
    panel.search.setText("cheet")
    assert panel.table.rowCount() == 1


def test_shortcuts_and_history_export(window: MainWindow, tmp_path) -> None:  # type: ignore[no-untyped-def]
    keys = {s.key().toString() for s in window._shortcuts}
    assert {"Ctrl+R", "Ctrl+1", "Ctrl+9"} <= keys
    target = window.history_panel.export_csv(tmp_path / "h.csv")
    assert target is not None and target.is_file()


def test_updates_card_shows_available_release(window: MainWindow) -> None:
    from app.core.updater import CheckStatus, ReleaseInfo, UpdateCheck

    release = ReleaseInfo(
        "9.9.9",
        "v9.9.9",
        "DroidWerk v9.9.9",
        "Great notes",
        "",
        False,
        "https://github.com/x/y",
        "DroidWerk-9.9.9-win64.zip",
        "https://a",
        50_000_000,
        "https://s",
    )
    card = window.settings_panel.updates
    card.show_check(UpdateCheck(CheckStatus.AVAILABLE, "Version 9.9.9 is available.", release))
    assert "9.9.9" in card.status.text()
    assert not card.notes.isHidden()
    assert window.update_button.text() == "Update available · v9.9.9"
    card.show_check(UpdateCheck(CheckStatus.ERROR, "Network error: offline"))
    assert "offline" in card.status.text()


def test_update_settings_persist(window: MainWindow) -> None:
    card = window.settings_panel.updates
    card.repo_edit.setText("someone/fork")
    card.prerelease.setChecked(True)
    window.settings_panel.save()
    assert window._ctx.settings.update_repository == "someone/fork"
    assert window._ctx.settings.include_prereleases is True
    assert window._ctx.updater.repository == "someone/fork"
