"""Flash & Recovery page: safe operations through the 10-step workflow plus official guidance."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.core.android_service import AndroidIdentity
from app.core.application import AppContext
from app.core.cancellation import CancelToken, ProgressCallback
from app.core.operation_manager import (
    DeviceOperation,
    OperationContext,
    OperationOutcome,
    OperationPlan,
    Step,
    StepResult,
    StepState,
)
from app.database.models import FirmwareRecord, OperationStatus
from app.recovery.account_recovery import NOT_SUPPORTED, TOPICS
from app.recovery.official_recovery import GUIDES, guide_for
from app.recovery.operations import FactoryImageFlashPlan, OtaSideloadPlan, RebootOperation
from app.recovery.recovery_validator import ATTESTATIONS, check_battery
from app.ui.theme import PALETTE
from app.ui.widgets import Badge, PageHeader, caps_label
from app.ui.workers import ProgressRunner

_STATE_ICON = {
    StepState.PASSED: ("✓", PALETTE["success"]),
    StepState.FAILED: ("✕", PALETTE["danger"]),
    StepState.SKIPPED: ("-", PALETTE["text_muted"]),
    StepState.NOT_APPLICABLE: ("·", PALETTE["text_dim"]),
}


def available_operations() -> list[DeviceOperation]:
    """Operations offered on the page, in display order."""
    return [
        RebootOperation("system"),
        RebootOperation("recovery"),
        RebootOperation("bootloader"),
        RebootOperation("fastbootd"),
        FactoryImageFlashPlan(),
        OtaSideloadPlan(),
    ]


def steps_html(checks: tuple[StepResult, ...], extra: str = "") -> str:
    """Render step results as coloured rich-text lines."""
    lines = []
    for r in checks:
        icon, color = _STATE_ICON[r.state]
        lines.append(
            f"<span style='color:{color}'><b>{icon}</b></span>&nbsp; "
            f"<b>{r.step.value}. {r.step.label}</b>: {r.detail}"
        )
    return "<br>".join(lines) + extra


class ConfirmDialog(QDialog):
    """Step 7: shows the plan, data-loss warning and ownership statements."""

    def __init__(
        self,
        plan: OperationPlan,
        op: DeviceOperation,
        battery: str,
        parent: QWidget | None = None,
        require_model: str | None = None,
        backup_note: str | None = None,
    ) -> None:
        super().__init__(parent)
        self._require_model = (require_model or "").strip()
        self.setWindowTitle(f"Confirm: {plan.title}")
        self.setMinimumWidth(640)
        layout = QVBoxLayout(self)
        mode = Badge(
            "DRY RUN · NO DEVICE COMMANDS" if plan.dry_run else "LIVE · COMMANDS WILL RUN",
            "success" if plan.dry_run else "warning",
        )
        layout.addWidget(mode, 0, Qt.AlignmentFlag.AlignLeft)
        if not op.live_supported:
            note = QLabel(f"Live execution unavailable: {op.unsupported_reason}")
            note.setWordWrap(True)
            note.setObjectName("PageSubtitle")
            layout.addWidget(note)
        layout.addWidget(caps_label("Device"))
        layout.addWidget(QLabel(plan.device))
        layout.addWidget(caps_label("Safety checks"))
        checks = QLabel(steps_html(plan.checks))
        checks.setTextFormat(Qt.TextFormat.RichText)
        checks.setWordWrap(True)
        layout.addWidget(checks)
        layout.addWidget(caps_label("Commands"))
        cmds = QLabel("<br>".join(plan.commands) or "—")
        cmds.setObjectName("MonoValue")
        cmds.setWordWrap(True)
        layout.addWidget(cmds)
        loss = QLabel(f"⚠  {plan.data_loss}")
        loss.setWordWrap(True)
        loss.setStyleSheet(
            "color: "
            f"{PALETTE['danger'] if 'ERASE' in plan.data_loss.upper() else PALETTE['warning']};"
            "font-weight: 600;"
        )
        layout.addWidget(loss)
        layout.addWidget(QLabel(f"Battery: {battery}"))

        if backup_note:
            backup = QLabel(f"🛟  {backup_note}")
            backup.setWordWrap(True)
            backup.setObjectName("CardNote")
            layout.addWidget(backup)

        self.boxes: dict[str, QCheckBox] = {}
        for key, text in ATTESTATIONS:
            box = QCheckBox(text)
            box.toggled.connect(self._update)
            self.boxes[key] = box
            layout.addWidget(box)

        self.model_field: QLineEdit | None = None
        if self._require_model:
            layout.addWidget(caps_label(f"Type the device model to confirm: {self._require_model}"))
            self.model_field = QLineEdit()
            self.model_field.setPlaceholderText(self._require_model)
            self.model_field.textChanged.connect(self._update)
            layout.addWidget(self.model_field)

        self.failed = any(
            c.state is StepState.FAILED
            for c in plan.checks
            if c.step is not Step.CHECK_PREREQUISITES
        )
        if self.failed:
            blocked = QLabel("A safety check failed: the operation cannot run.")
            blocked.setStyleSheet(f"color: {PALETTE['danger']}; font-weight: 600;")
            layout.addWidget(blocked)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(
            "Run dry run" if plan.dry_run else "Run operation"
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._update()

    def attestations(self) -> dict[str, bool]:
        """Which statements were confirmed."""
        return {k: b.isChecked() for k, b in self.boxes.items()}

    def _update(self) -> None:
        ok = not self.failed and self.boxes["owner"].isChecked()
        if self._require_model and self.model_field is not None:
            typed = self.model_field.text().strip().lower()
            ok = ok and typed == self._require_model.lower()
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(ok)


class RecoveryPanel(QWidget):
    """Operations, official recovery guides and account guidance."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._active: AndroidIdentity | None = None
        self._operations = available_operations()
        self._runner = ProgressRunner(self)
        self._runner.progress.connect(self._on_progress)
        self._runner.finished.connect(self._on_finished)
        self._runner.failed.connect(lambda m: self._set_result(f"Failed: {m}", "danger"))
        self._runner.cancelled.connect(lambda: self._set_result("Cancelled.", "muted"))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(12)
        header = PageHeader(
            "Flash & Recovery",
            "Every operation passes the 10-step safety workflow: identify, verify, validate, "
            "explain data loss, confirm, execute, log, verify the result.",
            eyebrow="Service",
        )
        self.mode_badge = Badge("", "success")
        header.action_row.addWidget(self.mode_badge)
        layout.addWidget(header)

        columns = QHBoxLayout()
        columns.setSpacing(16)
        layout.addLayout(columns, 1)

        # ---- left: operations
        left = QFrame()
        left.setObjectName("Card")
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(18, 16, 18, 16)
        left_layout.addWidget(caps_label("Operation", "CardTitle"))
        form = QFormLayout()
        self.device_label = QLabel("No device selected")
        self.device_label.setObjectName("MonoValue")
        self.device_label.setWordWrap(True)
        form.addRow("Active device", self.device_label)
        self.firmware_combo = QComboBox()
        form.addRow("Package", self.firmware_combo)
        left_layout.addLayout(form)
        self.op_list = QListWidget()
        self.op_list.setObjectName("NavList")
        for op in self._operations:
            item = QListWidgetItem(op.title + ("" if op.live_supported else "   · plan only"))
            item.setToolTip(op.description)
            self.op_list.addItem(item)
        self.op_list.setCurrentRow(0)
        self.op_list.setMinimumHeight(250)
        left_layout.addWidget(self.op_list)
        run_row = QHBoxLayout()
        self.start_button = QPushButton("Start…")
        self.start_button.setProperty("primary", True)
        self.start_button.clicked.connect(self.start_selected)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self._runner.cancel)
        self.cancel_button.setEnabled(False)
        run_row.addStretch(1)
        run_row.addWidget(self.cancel_button)
        run_row.addWidget(self.start_button)
        left_layout.addLayout(run_row)
        self.progress = QProgressBar()
        self.progress.setRange(0, 10)
        self.progress.setVisible(False)
        left_layout.addWidget(self.progress)
        self.result_label = QLabel()
        self.result_label.setWordWrap(True)
        self.result_label.setTextFormat(Qt.TextFormat.RichText)
        left_layout.addWidget(self.result_label)
        left_layout.addStretch(1)
        columns.addWidget(left, 1)

        # ---- right: guidance
        right = QFrame()
        right.setObjectName("Card")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(18, 16, 18, 16)
        right_layout.addWidget(caps_label("Official recovery guide", "CardTitle"))
        self.guide_combo = QComboBox()
        for key, guide in GUIDES.items():
            self.guide_combo.addItem(guide.manufacturer, key)
        self.guide_combo.setCurrentIndex(self.guide_combo.findData("generic"))
        self.guide_combo.currentIndexChanged.connect(self._show_guide)
        self._guide_chosen_by_user = False
        self.guide_combo.activated.connect(self._mark_guide_chosen)
        right_layout.addWidget(self.guide_combo)
        self.guide_text = QLabel()
        self.guide_text.setWordWrap(True)
        self.guide_text.setTextFormat(Qt.TextFormat.RichText)
        self.guide_text.setOpenExternalLinks(True)
        self.guide_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        right_layout.addWidget(self.guide_text)
        right_layout.addSpacing(8)
        right_layout.addWidget(caps_label("Account & screen-lock recovery", "CardTitle"))
        self.topic_combo = QComboBox()
        for t in TOPICS:
            self.topic_combo.addItem(t.title, t.key)
        self.topic_combo.currentIndexChanged.connect(self._show_topic)
        right_layout.addWidget(self.topic_combo)
        self.topic_text = QLabel()
        self.topic_text.setWordWrap(True)
        self.topic_text.setTextFormat(Qt.TextFormat.RichText)
        self.topic_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        right_layout.addWidget(self.topic_text)
        policy = QLabel(NOT_SUPPORTED)
        policy.setWordWrap(True)
        policy.setObjectName("CardNote")
        right_layout.addWidget(policy)
        right_layout.addStretch(1)
        columns.addWidget(right, 1)

        self.refresh_safety()
        self.reload_firmware()
        self._show_guide()
        self._show_topic()

    # ---------------------------------------------------------------- state
    def refresh_safety(self) -> None:
        """Reflect the dry-run setting."""
        if self._ctx.settings.dry_run:
            self.mode_badge.update_badge("DRY-RUN MODE · SIMULATION ONLY", "success")
        else:
            self.mode_badge.update_badge("LIVE MODE · COMMANDS WILL RUN", "warning")

    def reload_firmware(self) -> None:
        """Refresh the package selector from the library."""
        self.firmware_combo.clear()
        self.firmware_combo.addItem("— none —", None)
        for rec in self._ctx.firmware_manager.library():
            self.firmware_combo.addItem(
                f"{rec.manufacturer} {rec.model} {rec.version} [{rec.verification_status.value}]",
                rec.id,
            )

    def set_active(self, identity: AndroidIdentity | None) -> None:
        """Follow the globally selected active device."""
        self._active = identity
        if identity is None:
            self.device_label.setText("No device selected")
        else:
            self.device_label.setText(
                f"{identity.display_name} · {identity.source}/{identity.state}"
            )
            if not self._guide_chosen_by_user:
                guide = guide_for(identity.manufacturer or identity.brand)
                key = next(k for k, g in GUIDES.items() if g is guide)
                self.guide_combo.setCurrentIndex(self.guide_combo.findData(key))

    def selected_identity(self) -> AndroidIdentity | None:
        """The active device."""
        return self._active

    def selected_firmware(self) -> FirmwareRecord | None:
        """Package chosen in the package selector."""
        fid = self.firmware_combo.currentData()
        return next((r for r in self._ctx.firmware_manager.library() if r.id == fid), None)

    # ---------------------------------------------------------------- run
    def build_context(self, attestations: dict[str, bool] | None = None) -> OperationContext:
        """Operation context from the current selections and settings."""
        return OperationContext(
            identity=self.selected_identity(),
            dry_run=self._ctx.settings.dry_run,
            firmware=self.selected_firmware(),
            attestations=attestations or {},
        )

    def start_selected(self) -> None:
        """Start the operation highlighted in the list."""
        self.start_operation(self._operations[self.op_list.currentRow()])

    def start_operation(self, op: DeviceOperation) -> None:
        """Preflight, confirm (step 7) and run ``op`` in the background."""
        manager = self._ctx.operation_manager
        plan = manager.plan(op, self.build_context({"owner": True, "backup": True}))
        battery = check_battery(self.selected_identity(), self._ctx.device_manager.android)
        require_model, backup_note = self._prepare_flash_safety(op)
        dialog = ConfirmDialog(
            plan, op, battery.detail, self, require_model=require_model, backup_note=backup_note
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            self._set_result("Not confirmed: nothing was run.", "muted")
            return
        self.run_operation(op, self.build_context(dialog.attestations()))

    def _prepare_flash_safety(self, op: DeviceOperation) -> tuple[str | None, str | None]:
        """For a flash plan, capture a restore point and describe the safety backup.

        Returns ``(require_model, backup_note)`` — the model to type to confirm, and a note on
        the restore point and whether a matching restore image is in the library.
        """
        identity = self.selected_identity()
        if not op.needs_firmware or identity is None:
            return None, None
        try:
            point, _path = self._ctx.restore_points.capture(identity)
        except OSError as exc:
            return identity.model, f"Could not save a restore point: {exc}"
        records = self._ctx.firmware_manager.library()
        restore_image = self._ctx.restore_points.restore_image_in_library(identity, records)
        if restore_image is not None:
            image_note = (
                f"restore image in library: {restore_image.manufacturer} {restore_image.version}"
            )
        else:
            image_note = (
                "no matching restore image in the library yet — download the current build first "
                "(Firmware Manager) so you can return to it"
            )
        note = f"Safety backup: restore point saved ({point.summary()}); {image_note}."
        return identity.model, note

    def run_operation(self, op: DeviceOperation, ctx: OperationContext) -> bool:
        """Run an already-confirmed operation on a worker thread."""
        manager = self._ctx.operation_manager

        def work(progress: ProgressCallback, cancel: CancelToken) -> OperationOutcome:
            return manager.run(
                op,
                ctx,
                confirm=lambda _plan: True,
                on_step=lambda r: progress(r.step.value, 10),
                cancel=cancel,
            )

        started = self._runner.submit(work)
        if started:
            self.progress.setValue(0)
            self.progress.setVisible(True)
            self.start_button.setEnabled(False)
            self.cancel_button.setEnabled(True)
            self.result_label.setText(f"Running {op.title}…")
        return started

    def _on_progress(self, step: int, _total: int) -> None:
        self.progress.setValue(step)
        self.progress.setFormat(f"Step {step}/10 · {Step(step).label}")

    def _on_finished(self, outcome: object) -> None:
        if not isinstance(outcome, OperationOutcome):
            return
        tone = {
            OperationStatus.SUCCEEDED: "success",
            OperationStatus.FAILED: "danger",
        }.get(outcome.status, "muted")
        prefix = (
            "Dry run completed"
            if outcome.dry_run and outcome.succeeded
            else (outcome.status.value.capitalize())
        )
        self._set_result(f"{prefix}: {outcome.message}", tone, steps_html(outcome.steps))

    def _set_result(self, text: str, tone: str, steps: str = "") -> None:
        self.progress.setVisible(False)
        self.start_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        color = {"success": PALETTE["success"], "danger": PALETTE["danger"]}.get(
            tone, PALETTE["text_muted"]
        )
        self.result_label.setText(
            f"<span style='color:{color};font-weight:600'>{text}</span>"
            + (f"<br><br>{steps}" if steps else "")
        )

    # ---------------------------------------------------------------- guidance
    def _mark_guide_chosen(self) -> None:
        self._guide_chosen_by_user = True

    def _show_guide(self) -> None:
        guide = GUIDES[self.guide_combo.currentData() or "generic"]

        def link(text: str) -> str:
            import re

            return re.sub(
                r"(https://\S+)", rf"<a style='color:{PALETTE['accent']}' href='\1'>\1</a>", text
            )

        tools = "".join(f"<li>{link(t)}</li>" for t in guide.official_tools)
        reset = "".join(f"<li>{s}</li>" for s in guide.factory_reset)
        notes = "".join(f"<p style='color:{PALETTE['text_dim']}'>{n}</p>" for n in guide.notes)
        self.guide_text.setText(
            f"<p><b>Recovery:</b> {guide.recovery_keys}</p>"
            f"<p><b>Bootloader / download:</b> {guide.bootloader_keys}</p>"
            f"<p><b>Official tools</b></p><ul>{tools}</ul>"
            f"<p><b>Factory reset from recovery</b></p><ol>{reset}</ol>{notes}"
        )

    def _show_topic(self) -> None:
        key = self.topic_combo.currentData()
        t = next(x for x in TOPICS if x.key == key)
        import re

        steps = "".join(
            "<li>"
            + re.sub(r"(https://\S+)", rf"<a style='color:{PALETTE['accent']}' href='\1'>\1</a>", s)
            + "</li>"
            for s in t.steps
        )
        self.topic_text.setText(f"<p>{t.summary}</p><ol>{steps}</ol>")
        self.topic_text.setOpenExternalLinks(True)
