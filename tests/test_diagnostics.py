"""Diagnostics rules, boot monitor, reports, operation workflow and recovery guidance."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.communication.adb_manager import AdbManager, AdbState
from app.communication.fastboot_manager import FastbootManager
from app.communication.platform_tools import PlatformTools, ToolInfo
from app.communication.usb_manager import UsbInterface, UsbScanResult
from app.core.android_service import AndroidIdentity, AndroidPollResult, AndroidService
from app.core.cancellation import CancelToken
from app.core.operation_manager import (
    DeviceOperation,
    OperationContext,
    OperationManager,
    Step,
    StepResult,
    StepState,
    wait_for_identity,
)
from app.database.models import FirmwareRecord, OperationStatus, VerificationStatus
from app.database.repositories import DiagnosticRepository, OperationRepository
from app.diagnostics import Category, Finding, Severity, recommendations
from app.diagnostics.boot_diagnostics import BootMonitor, diagnose_boot
from app.diagnostics.device_diagnostics import diagnose_connection
from app.diagnostics.modem_diagnostics import diagnose_modem
from app.diagnostics.report_generator import DiagnosticResult, ReportGenerator
from app.recovery.account_recovery import NOT_SUPPORTED, TOPICS, topic
from app.recovery.official_recovery import GUIDES, guide_for
from app.recovery.operations import FactoryImageFlashPlan, OtaSideloadPlan, RebootOperation
from app.recovery.recovery_validator import check_battery, missing_attestations

TOOLS = PlatformTools(adb=ToolInfo("adb", Path("adb.exe"), "35"))
NO_TOOLS = PlatformTools()


def ident(**kw: object) -> AndroidIdentity:
    values: dict[str, object] = {
        "serial": "SER1",
        "source": "adb",
        "state": "device",
        "manufacturer": "Google",
        "model": "Pixel 7",
        "codename": "panther",
    }
    values.update(kw)
    return AndroidIdentity(**values)  # type: ignore[arg-type]


def codes(findings: list[Finding]) -> set[str]:
    return {f.code for f in findings}


# ---------------------------------------------------------------- connection diagnostics
def test_missing_tools_and_no_device(device_factory) -> None:  # type: ignore[no-untyped-def]
    scan = UsbScanResult(True, "mock", ())
    found = diagnose_connection(scan, None, NO_TOOLS)
    assert {"tools.missing", "usb.no_device"} <= codes(found)


def test_driver_and_cable_problems(device_factory) -> None:  # type: ignore[no-untyped-def]
    scan = UsbScanResult(
        True,
        "mock",
        (
            device_factory(problem_code=28),
            device_factory(
                vid="0000", pid="0002", instance="5&X&0&1", name="Unknown", problem_code=43
            ),
        ),
    )
    found = diagnose_connection(scan, AndroidPollResult(True, False), TOOLS)
    assert "usb.driver_missing" in codes(found)
    cable = next(f for f in found if f.code == "usb.descriptor_failed")
    assert cable.category is Category.HARDWARE


def test_low_level_modes_are_explained(device_factory) -> None:  # type: ignore[no-untyped-def]
    edl = device_factory(
        vid="05C6", pid="9008", instance="5&E&0&1", name="Qualcomm HS-USB QDLoader 9008"
    )
    found = diagnose_connection(UsbScanResult(True, "mock", (edl,)), None, TOOLS)
    assert "usb.low_level_mode" in codes(found)


def test_usb_visible_but_not_adb(device_factory) -> None:  # type: ignore[no-untyped-def]
    scan = UsbScanResult(True, "mock", (device_factory(interfaces=(UsbInterface("MTP"),)),))
    found = diagnose_connection(scan, AndroidPollResult(True, False), TOOLS)
    assert "adb.not_visible" in codes(found)


def test_unauthorized_and_tool_errors() -> None:
    poll = AndroidPollResult(
        True, False, (ident(state="unauthorized", model=None),), ("adb: timeout",)
    )
    found = diagnose_connection(UsbScanResult(True, "mock", ()), poll, TOOLS)
    assert {"adb.unauthorized", "tools.error"} <= codes(found)


# ---------------------------------------------------------------- boot diagnostics
def test_bootloop_detection() -> None:
    now = [0.0]
    monitor = BootMonitor(clock=lambda: now[0])
    booting = ident(boot_completed=False)
    for _ in range(4):
        monitor.observe((booting,))
        now[0] += 20
        monitor.observe(())
        now[0] += 20
    monitor.observe((booting,))
    assert monitor.reconnect_cycles("SER1") == 4
    found = diagnose_boot((booting,), monitor)
    loop = next(f for f in found if f.code == "boot.loop_suspected")
    assert loop.severity is Severity.CRITICAL and loop.category is Category.SOFTWARE


def test_reconnects_after_completed_boot_are_not_a_loop() -> None:
    now = [0.0]
    monitor = BootMonitor(clock=lambda: now[0])
    for _ in range(4):
        monitor.observe((ident(boot_completed=True),))
        now[0] += 10
        monitor.observe(())
        now[0] += 10
    assert "boot.loop_suspected" not in codes(diagnose_boot((ident(),), monitor))


def test_old_events_fall_out_of_window() -> None:
    now = [0.0]
    monitor = BootMonitor(clock=lambda: now[0])
    for _ in range(3):
        monitor.observe((ident(),))
        monitor.observe(())
    now[0] += 10_000
    assert monitor.reconnect_cycles("SER1") == 0


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"source": "fastboot", "state": "fastboot"}, "boot.fastboot_mode"),
        ({"state": "recovery"}, "boot.recovery_mode"),
        ({"boot_completed": False}, "boot.not_completed"),
        ({"verified_boot_state": "red", "boot_completed": True}, "boot.verified_red"),
        ({"verified_boot_state": "orange", "boot_completed": True}, "boot.verified_orange"),
        ({"verified_boot_state": "green", "boot_completed": True}, "boot.ok"),
    ],
)
def test_boot_states(kwargs: dict[str, object], code: str) -> None:
    assert code in codes(diagnose_boot((ident(**kwargs),)))


# ---------------------------------------------------------------- modem diagnostics
def test_modem_findings_never_include_imei() -> None:
    found = diagnose_modem(
        (ident(baseband="g5300q-230927", sim_state="READY,ABSENT", network_type="LTE"),)
    )
    assert {
        "modem.baseband",
        "modem.sim_ready",
        "modem.sim_absent",
        "modem.identity_not_read",
    } <= codes(found)
    assert any("(slot 2)" in f.title for f in found)


def test_unknown_baseband_is_warning() -> None:
    found = diagnose_modem((ident(baseband="unknown"),))
    assert next(f for f in found if f.code == "modem.baseband_unknown").severity is Severity.WARNING


def test_modem_skips_non_adb_devices() -> None:
    assert diagnose_modem((ident(source="fastboot", state="fastboot"),)) == []


# ---------------------------------------------------------------- reports
def test_recommendations_are_unique_and_ordered() -> None:
    f1 = Finding("a", "A", Severity.INFO, Category.INFORMATION, "", "do x")
    f2 = Finding("b", "B", Severity.CRITICAL, Category.SOFTWARE, "", "do y")
    f3 = Finding("c", "C", Severity.WARNING, Category.SOFTWARE, "", "do x")
    assert recommendations([f1, f2, f3]) == ["do y", "do x"]


def test_report_written_redacted_and_recorded(tmp_path: Path, db, registry) -> None:  # type: ignore[no-untyped-def]
    registry.register("SER1")
    repo = DiagnosticRepository(db)
    gen = ReportGenerator(tmp_path / "reports", repo, registry)
    result = DiagnosticResult(
        findings=(Finding("x", "Issue on SER1", Severity.WARNING, Category.SOFTWARE, "d", "r"),),
        identities=(ident(),),
    )
    json_path, html_path = gen.write(result)
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["overall"] == "warning"
    assert "SER1" not in json_path.read_text(encoding="utf-8")
    assert "SER1" not in html_path.read_text(encoding="utf-8")
    assert data["devices"][0]["identifier"].startswith("<serial:")
    assert repo.recent()[0].report_path == str(html_path)


def test_empty_result_is_ok() -> None:
    assert DiagnosticResult(findings=()).worst is Severity.OK


# ---------------------------------------------------------------- operation manager
class FakeOp(DeviceOperation):
    key = "fake"
    title = "Fake operation"

    def __init__(
        self, connection_ok: bool = True, verify_ok: bool = True, raises: Exception | None = None
    ) -> None:
        self.connection_ok, self.verify_ok, self.raises = connection_ok, verify_ok, raises
        self.executed = 0

    def check_connection(self, identity: AndroidIdentity) -> StepResult:
        return StepResult(
            Step.VERIFY_CONNECTION,
            StepState.PASSED if self.connection_ok else StepState.FAILED,
            "x",
        )

    def commands(self, ctx: OperationContext) -> list[str]:
        return ["fake command"]

    def execute(self, ctx: OperationContext, android: AndroidService) -> str:
        self.executed += 1
        if self.raises:
            raise self.raises
        return "done"

    def verify(self, ctx, android, cancel):  # type: ignore[no-untyped-def]
        return self.verify_ok, "verified" if self.verify_ok else "not seen"


@pytest.fixture
def ops(db):  # type: ignore[no-untyped-def]
    repo = OperationRepository(db)
    service = AndroidService(None, None)
    return OperationManager(repo, lambda: service), repo


def test_live_success_requires_verification(ops) -> None:  # type: ignore[no-untyped-def]
    manager, repo = ops
    op = FakeOp()
    outcome = manager.run(op, OperationContext(ident(), dry_run=False), confirm=lambda p: True)
    assert outcome.status is OperationStatus.SUCCEEDED and op.executed == 1
    assert [s.step for s in outcome.steps] == list(Step)
    assert repo.recent()[0].status is OperationStatus.SUCCEEDED


def test_unverified_result_is_failure(ops) -> None:  # type: ignore[no-untyped-def]
    manager, repo = ops
    outcome = manager.run(
        FakeOp(verify_ok=False), OperationContext(ident(), dry_run=False), confirm=lambda p: True
    )
    assert outcome.status is OperationStatus.FAILED
    assert "not verified" in outcome.message
    assert repo.recent()[0].error_message == outcome.message


def test_dry_run_never_executes(ops) -> None:  # type: ignore[no-untyped-def]
    manager, repo = ops
    op = FakeOp()
    outcome = manager.run(op, OperationContext(ident(), dry_run=True), confirm=lambda p: True)
    assert outcome.succeeded and outcome.dry_run and op.executed == 0
    assert "fake command" in outcome.message
    assert repo.recent()[0].operation_type == "dry-run:fake"


def test_declined_confirmation_is_cancelled(ops) -> None:  # type: ignore[no-untyped-def]
    manager, _ = ops
    op = FakeOp()
    outcome = manager.run(op, OperationContext(ident(), dry_run=False), confirm=lambda p: False)
    assert outcome.status is OperationStatus.CANCELLED and op.executed == 0


def test_failed_preflight_stops_before_confirmation(ops) -> None:  # type: ignore[no-untyped-def]
    manager, _ = ops
    asked = []
    outcome = manager.run(
        FakeOp(connection_ok=False),
        OperationContext(ident(), dry_run=False),
        confirm=lambda p: asked.append(p) or True,
    )
    assert outcome.status is OperationStatus.FAILED and asked == []


def test_no_device_fails_identification(ops) -> None:  # type: ignore[no-untyped-def]
    manager, _ = ops
    outcome = manager.run(FakeOp(), OperationContext(None), confirm=lambda p: True)
    assert outcome.status is OperationStatus.FAILED and outcome.steps[0].step is Step.IDENTIFY


def test_execution_error_is_reported(ops) -> None:  # type: ignore[no-untyped-def]
    manager, _ = ops
    outcome = manager.run(
        FakeOp(raises=RuntimeError("usb gone")),
        OperationContext(ident(), dry_run=False),
        confirm=lambda p: True,
    )
    assert outcome.status is OperationStatus.FAILED and "usb gone" in outcome.message


def test_cancel_before_execution(ops) -> None:  # type: ignore[no-untyped-def]
    manager, _ = ops
    token = CancelToken()
    token.cancel()
    op = FakeOp()
    outcome = manager.run(
        op, OperationContext(ident(), dry_run=False), confirm=lambda p: True, cancel=token
    )
    assert outcome.status is OperationStatus.CANCELLED and op.executed == 0


def test_steps_are_streamed(ops) -> None:  # type: ignore[no-untyped-def]
    manager, _ = ops
    seen: list[Step] = []
    manager.run(
        FakeOp(),
        OperationContext(ident(), dry_run=False),
        confirm=lambda p: True,
        on_step=lambda r: seen.append(r.step),
    )
    assert seen == list(Step)


# ---------------------------------------------------------------- reboot operation
def _devices(*lines: str) -> tuple[int, str, str]:
    return (0, "List of devices attached\n" + "\n".join(lines) + "\n", "")


def test_reboot_to_recovery_verified(db, fake_runner) -> None:  # type: ignore[no-untyped-def]
    runner = fake_runner(
        {
            ("adb", "-s", "SER1", "reboot", "recovery"): (0, "", ""),
            ("adb", "devices", "-l"): _devices("SER1  recovery"),
            ("adb", "-s", "SER1", "shell", "getprop"): (0, "[ro.product.model]: [Pixel 7]\n", ""),
        }
    )
    service = AndroidService(AdbManager(Path("adb"), runner=runner), None)
    manager = OperationManager(OperationRepository(db), lambda: service)
    op = RebootOperation("recovery", verify_timeout=5)
    outcome = manager.run(op, OperationContext(ident(), dry_run=False), confirm=lambda p: True)
    assert outcome.succeeded, outcome.message
    assert ("adb", "-s", "SER1", "reboot", "recovery") in runner.calls


def test_reboot_unverified_when_device_never_returns(db, fake_runner) -> None:  # type: ignore[no-untyped-def]
    runner = fake_runner(
        {
            ("adb", "-s", "SER1", "reboot", "bootloader"): (0, "", ""),
            ("adb", "devices", "-l"): _devices(),
        }
    )
    fb = fake_runner({("fastboot", "devices"): (0, "", "")})
    service = AndroidService(
        AdbManager(Path("adb"), runner=runner), FastbootManager(Path("fastboot"), runner=fb)
    )
    manager = OperationManager(OperationRepository(db), lambda: service)
    op = RebootOperation("bootloader", verify_timeout=0.01)
    outcome = manager.run(op, OperationContext(ident(), dry_run=False), confirm=lambda p: True)
    assert outcome.status is OperationStatus.FAILED
    assert "did not reappear" in outcome.message


def test_reboot_connection_rules() -> None:
    op = RebootOperation("recovery")
    assert op.check_connection(ident(state="unauthorized")).state is StepState.FAILED
    assert op.check_connection(ident(state="recovery")).state is StepState.FAILED  # already there
    assert op.check_connection(ident(source="fastboot", state="fastboot")).state is StepState.PASSED
    with pytest.raises(ValueError):
        RebootOperation("edl")


def test_wait_for_identity_times_out_without_sleeping_for_real() -> None:
    clock = [0.0]

    class Empty(AndroidService):
        def poll(self):  # type: ignore[no-untyped-def]
            return AndroidPollResult(True, False)

    found = wait_for_identity(
        Empty(None, None),
        lambda i: True,
        CancelToken(),
        timeout=10,
        sleep=lambda s: clock.__setitem__(0, clock[0] + s),
        clock=lambda: clock[0],
    )
    assert found is None


# ---------------------------------------------------------------- firmware plans (dry-run only)
def test_flash_plans_are_dry_run_only() -> None:
    for plan in (FactoryImageFlashPlan(), OtaSideloadPlan()):
        assert plan.live_supported is False and plan.unsupported_reason


def test_factory_plan_requires_unlocked_bootloader_and_verified_package(ops) -> None:  # type: ignore[no-untyped-def]
    plan = FactoryImageFlashPlan()
    assert (
        plan.check_connection(
            ident(source="fastboot", state="fastboot", bootloader_unlocked=False)
        ).state
        is StepState.FAILED
    )
    assert plan.check_connection(ident()).state is StepState.FAILED
    unverified = FirmwareRecord(
        1, "Google", "panther", "x", None, "nowhere.zip", None, "s", VerificationStatus.UNVERIFIED
    )
    ctx = OperationContext(ident(), firmware=unverified)
    assert plan.check_firmware(ctx).state is StepState.FAILED
    assert plan.check_prerequisites(OperationContext(ident())).state is StepState.FAILED
    manager, _ = ops
    outcome = manager.run(plan, OperationContext(ident(), dry_run=False), confirm=lambda p: True)
    assert outcome.status is OperationStatus.FAILED  # never reaches execution


# ---------------------------------------------------------------- recovery guidance
def test_guides_cover_supported_brands() -> None:
    for brand in ("Google", "samsung", "Redmi", "OnePlus", "realme", "vivo", "TECNO", "motorola"):
        assert guide_for(brand) is not GUIDES["generic"], brand
    assert guide_for("Fairphone") is GUIDES["generic"]
    assert guide_for(None) is GUIDES["generic"]


def test_guidance_never_offers_bypass() -> None:
    assert "does not remove frp" in NOT_SUPPORTED.lower()
    text = " ".join(
        [t.summary + " ".join(t.steps) for t in TOPICS]
        + [" ".join(g.official_tools) for g in GUIDES.values()]
    ).lower()
    for forbidden in ("bypass tool", "frp unlock tool", "remove frp", "imei repair", "imei change"):
        assert forbidden not in text
    assert topic("frp").title
    with pytest.raises(KeyError):
        topic("nope")


def test_battery_precheck(fake_runner) -> None:  # type: ignore[no-untyped-def]
    runner = fake_runner(
        {
            ("adb", "-s", "SER1", "shell", "dumpsys", "battery"): (
                0,
                "Current Battery Service state:\n  level: 42\n  scale: 100\n",
                "",
            )
        }
    )
    service = AndroidService(AdbManager(Path("adb"), runner=runner), None)
    check = check_battery(ident(), service)
    assert check.passed is False and "42 %" in check.detail
    assert check_battery(ident(state=AdbState.RECOVERY.value), service).passed is None
    assert check_battery(None, None).passed is None


def test_missing_attestations() -> None:
    assert missing_attestations({"owner": True}, ("owner", "backup")) == [
        "I have backed up my data, or I accept that it may be lost."
    ]
