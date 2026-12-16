"""The mandatory 10-step safety workflow for every device operation.

1. Identify device → 2. Verify connection → 3. Validate compatibility → 4. Validate firmware
→ 5. Check prerequisites → 6. Explain data loss → 7. Explicit confirmation → 8. Execute
→ 9. Capture logs → 10. Verify result

An operation is recorded as ``succeeded`` **only** when step 10 confirms the result on the
device. Dry runs stop after step 7 and are recorded as ``dry-run:<key>``. Operations whose live
execution has not been verified on real hardware declare ``live_supported = False`` and can only
be dry-run.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import IntEnum, StrEnum

from app.core.android_service import AndroidIdentity, AndroidService
from app.core.cancellation import CancelToken, OperationCancelledError
from app.core.logging_config import get_logger
from app.database.database import DatabaseError
from app.database.models import FirmwareRecord, OperationStatus
from app.database.repositories import OperationRepository

log = get_logger("operations")


class Step(IntEnum):
    """The ten workflow steps, in order."""

    IDENTIFY = 1
    VERIFY_CONNECTION = 2
    VALIDATE_COMPATIBILITY = 3
    VALIDATE_FIRMWARE = 4
    CHECK_PREREQUISITES = 5
    EXPLAIN_DATA_LOSS = 6
    CONFIRM = 7
    EXECUTE = 8
    CAPTURE_LOGS = 9
    VERIFY_RESULT = 10

    @property
    def label(self) -> str:
        """Human-readable step name."""
        return _STEP_LABELS[self]


_STEP_LABELS = {
    Step.IDENTIFY: "Identify device",
    Step.VERIFY_CONNECTION: "Verify connection",
    Step.VALIDATE_COMPATIBILITY: "Validate compatibility",
    Step.VALIDATE_FIRMWARE: "Validate firmware source and integrity",
    Step.CHECK_PREREQUISITES: "Check prerequisites",
    Step.EXPLAIN_DATA_LOSS: "Explain possible data loss",
    Step.CONFIRM: "Explicit confirmation",
    Step.EXECUTE: "Execute",
    Step.CAPTURE_LOGS: "Capture logs",
    Step.VERIFY_RESULT: "Verify result",
}


class StepState(StrEnum):
    """Outcome of one step."""

    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    NOT_APPLICABLE = "n/a"


@dataclass(frozen=True)
class StepResult:
    """One step's outcome and explanation."""

    step: Step
    state: StepState
    detail: str


@dataclass
class OperationContext:
    """Inputs for one run."""

    identity: AndroidIdentity | None
    dry_run: bool = True
    firmware: FirmwareRecord | None = None
    attestations: dict[str, bool] = field(default_factory=dict)


@dataclass(frozen=True)
class OperationPlan:
    """What the user is asked to confirm (step 7)."""

    title: str
    device: str
    commands: tuple[str, ...]
    data_loss: str
    dry_run: bool
    checks: tuple[StepResult, ...]


@dataclass(frozen=True)
class OperationOutcome:
    """Final result of :meth:`OperationManager.run`."""

    status: OperationStatus
    message: str
    steps: tuple[StepResult, ...]
    dry_run: bool
    operation_id: int | None = None

    @property
    def succeeded(self) -> bool:
        """True only for a verified (or dry-run completed) operation."""
        return self.status is OperationStatus.SUCCEEDED


class DeviceOperation(ABC):
    """Base class for operations. Subclasses implement validation, execution and verification."""

    key: str = ""
    title: str = ""
    description: str = ""
    #: Text shown at step 6. ``None`` means the operation never touches user data.
    data_loss: str | None = None
    needs_firmware: bool = False
    #: False until the live path has been verified on real hardware.
    live_supported: bool = True
    unsupported_reason: str = ""

    @abstractmethod
    def check_connection(self, identity: AndroidIdentity) -> StepResult:
        """Step 2: is the device in a state this operation can use?"""

    def check_compatibility(self, ctx: OperationContext) -> StepResult:
        """Step 3 (default: not applicable)."""
        del ctx
        return StepResult(Step.VALIDATE_COMPATIBILITY, StepState.NOT_APPLICABLE, "No package")

    def check_firmware(self, ctx: OperationContext) -> StepResult:
        """Step 4 (default: not applicable)."""
        del ctx
        return StepResult(Step.VALIDATE_FIRMWARE, StepState.NOT_APPLICABLE, "No package")

    def check_prerequisites(self, ctx: OperationContext) -> StepResult:
        """Step 5 (default: passes)."""
        del ctx
        return StepResult(Step.CHECK_PREREQUISITES, StepState.PASSED, "No extra prerequisites")

    @abstractmethod
    def commands(self, ctx: OperationContext) -> list[str]:
        """Exact commands that would run (shown for confirmation and dry runs)."""

    @abstractmethod
    def execute(self, ctx: OperationContext, android: AndroidService) -> str:
        """Step 8: run the operation. Return a short log line."""

    @abstractmethod
    def verify(
        self, ctx: OperationContext, android: AndroidService, cancel: CancelToken
    ) -> tuple[bool, str]:
        """Step 10: confirm the result on the device."""


StepCallback = Callable[[StepResult], None]
ConfirmCallback = Callable[[OperationPlan], bool]


class OperationManager:
    """Runs :class:`DeviceOperation` instances through the 10-step workflow."""

    def __init__(
        self,
        operations: OperationRepository,
        android: Callable[[], AndroidService | None],
    ) -> None:
        self._repo = operations
        self._android = android

    def preflight(self, op: DeviceOperation, ctx: OperationContext) -> list[StepResult]:
        """Run steps 1-6 without side effects (used for the confirmation dialog)."""
        results: list[StepResult] = []
        identity = ctx.identity
        if identity is None:
            results.append(StepResult(Step.IDENTIFY, StepState.FAILED, "No identified device."))
            return results
        results.append(
            StepResult(
                Step.IDENTIFY,
                StepState.PASSED,
                f"{identity.display_name} ({identity.masked_serial})",
            )
        )
        results.append(op.check_connection(identity))
        results.append(op.check_compatibility(ctx))
        results.append(op.check_firmware(ctx))
        results.append(op.check_prerequisites(ctx))
        results.append(
            StepResult(
                Step.EXPLAIN_DATA_LOSS,
                StepState.PASSED,
                op.data_loss or "This operation does not modify user data.",
            )
        )
        return results

    def plan(self, op: DeviceOperation, ctx: OperationContext) -> OperationPlan:
        """Everything the confirmation dialog shows."""
        checks = tuple(self.preflight(op, ctx))
        return OperationPlan(
            title=op.title,
            device=ctx.identity.display_name if ctx.identity else "—",
            commands=tuple(op.commands(ctx)) if ctx.identity else (),
            data_loss=op.data_loss or "No user data is modified.",
            dry_run=ctx.dry_run or not op.live_supported,
            checks=checks,
        )

    def run(
        self,
        op: DeviceOperation,
        ctx: OperationContext,
        confirm: ConfirmCallback,
        on_step: StepCallback | None = None,
        cancel: CancelToken | None = None,
    ) -> OperationOutcome:
        """Execute the full workflow. Never raises for expected failures."""
        cancel = cancel or CancelToken()
        dry_run = ctx.dry_run or not op.live_supported
        steps: list[StepResult] = []

        def emit(result: StepResult) -> None:
            steps.append(result)
            if on_step is not None:
                on_step(result)

        op_type = f"dry-run:{op.key}" if dry_run else op.key
        try:
            op_id: int | None = self._repo.start(op_type)
        except DatabaseError as exc:
            log.error("Cannot record operation", extra={"ctx": {"error": str(exc)}})
            op_id = None

        def finish(status: OperationStatus, message: str) -> OperationOutcome:
            if op_id is not None:
                try:
                    self._repo.finish(
                        op_id,
                        status,
                        result=message if status is OperationStatus.SUCCEEDED else None,
                        error_message=None if status is OperationStatus.SUCCEEDED else message,
                    )
                except DatabaseError as exc:
                    log.error("Cannot finish operation record", extra={"ctx": {"error": str(exc)}})
            log.info(
                "Operation finished",
                extra={"ctx": {"operation": op.key, "status": status.value, "dry_run": dry_run}},
            )
            return OperationOutcome(status, message, tuple(steps), dry_run, op_id)

        # Steps 1-6
        for result in self.preflight(op, ctx):
            emit(result)
            if result.state is StepState.FAILED:
                return finish(
                    OperationStatus.FAILED, f"{result.step.label} failed: {result.detail}"
                )

        # Step 7
        plan = self.plan(op, ctx)
        try:
            cancel.raise_if_cancelled()
            confirmed = confirm(plan)
        except OperationCancelledError:
            confirmed = False
        if not confirmed:
            emit(StepResult(Step.CONFIRM, StepState.FAILED, "Not confirmed by the user."))
            return finish(OperationStatus.CANCELLED, "Cancelled before execution.")
        emit(StepResult(Step.CONFIRM, StepState.PASSED, "Confirmed by the user."))

        if dry_run:
            for step in (Step.EXECUTE, Step.CAPTURE_LOGS, Step.VERIFY_RESULT):
                emit(StepResult(step, StepState.SKIPPED, "Dry run: no device command executed."))
            return finish(
                OperationStatus.SUCCEEDED,
                "Dry run completed. Would run: " + " && ".join(plan.commands),
            )

        android = self._android()
        if android is None:
            emit(StepResult(Step.EXECUTE, StepState.FAILED, "Platform-tools are not available."))
            return finish(OperationStatus.FAILED, "Platform-tools are not available.")

        # Step 8
        try:
            cancel.raise_if_cancelled()
            line = op.execute(ctx, android)
        except OperationCancelledError:
            emit(StepResult(Step.EXECUTE, StepState.SKIPPED, "Cancelled before execution."))
            return finish(OperationStatus.CANCELLED, "Cancelled before execution.")
        except Exception as exc:  # report every execution failure, never hide it
            emit(StepResult(Step.EXECUTE, StepState.FAILED, str(exc)))
            return finish(OperationStatus.FAILED, f"Execution failed: {exc}")
        emit(StepResult(Step.EXECUTE, StepState.PASSED, line))

        # Step 9
        emit(StepResult(Step.CAPTURE_LOGS, StepState.PASSED, "Recorded in the operation log."))

        # Step 10
        try:
            ok, detail = op.verify(ctx, android, cancel)
        except OperationCancelledError:
            emit(StepResult(Step.VERIFY_RESULT, StepState.SKIPPED, "Verification cancelled."))
            return finish(
                OperationStatus.CANCELLED,
                "Command was sent but the result was not verified (cancelled).",
            )
        emit(StepResult(Step.VERIFY_RESULT, StepState.PASSED if ok else StepState.FAILED, detail))
        if not ok:
            return finish(OperationStatus.FAILED, f"Result not verified: {detail}")
        return finish(OperationStatus.SUCCEEDED, detail)


def wait_for_identity(
    android: AndroidService,
    match: Callable[[AndroidIdentity], bool],
    cancel: CancelToken,
    timeout: float = 90.0,
    interval: float = 2.0,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> AndroidIdentity | None:
    """Poll until an identity satisfies ``match`` or ``timeout`` expires."""
    deadline = clock() + timeout
    while clock() < deadline:
        cancel.raise_if_cancelled()
        for identity in android.poll().identities:
            if match(identity):
                return identity
        sleep(interval)
    return None
