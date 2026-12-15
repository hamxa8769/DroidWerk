"""Diagnostics page: run rule-based diagnosis, view findings and generate reports."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.core.application import AppContext
from app.core.device_manager import RefreshOutcome
from app.database.database import DatabaseError
from app.diagnostics import Finding, Severity
from app.diagnostics.report_generator import DiagnosticResult
from app.ui.theme import PALETTE
from app.ui.widgets import Badge, PageHeader, caps_label

SEVERITY_TONE = {
    Severity.OK: "success",
    Severity.INFO: "info",
    Severity.WARNING: "warning",
    Severity.CRITICAL: "danger",
}
SEVERITY_COLOR = {
    Severity.OK: PALETTE["success"],
    Severity.INFO: PALETTE["signal"],
    Severity.WARNING: PALETTE["warning"],
    Severity.CRITICAL: PALETTE["danger"],
}


class FindingCard(QFrame):
    """A single finding with a coloured severity edge."""

    def __init__(self, finding: Finding, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        color = SEVERITY_COLOR[finding.severity]
        self.setStyleSheet(f"#Card {{ border-left: 3px solid {color}; }}")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(4)
        top = QHBoxLayout()
        top.addWidget(Badge(finding.severity.label.upper(), SEVERITY_TONE[finding.severity]))
        top.addWidget(Badge(finding.category.value.upper(), "muted"))
        title = QLabel(finding.title)
        title.setStyleSheet("font-weight: 600; font-size: 11pt;")
        top.addWidget(title, 1)
        layout.addLayout(top)
        detail = QLabel(finding.detail)
        detail.setWordWrap(True)
        detail.setObjectName("PageSubtitle")
        layout.addWidget(detail)
        if finding.recommendation:
            rec = QLabel(f"→ {finding.recommendation}")
            rec.setWordWrap(True)
            rec.setStyleSheet(f"color: {PALETTE['accent']};")
            layout.addWidget(rec)


class DiagnosticsPanel(QWidget):
    """Runs :class:`~app.diagnostics.service.DiagnosticsService` on the latest refresh."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._outcome: RefreshOutcome | None = None
        self._result: DiagnosticResult | None = None
        self._last_report: Path | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(12)
        header = PageHeader(
            "Diagnostics",
            "Software and connection diagnosis from USB, ADB and Fastboot observations. Hardware "
            "assessments are indications only.",
            eyebrow="Health",
        )
        self.overall = Badge("NOT RUN", "muted")
        self.run_button = QPushButton("Run diagnosis")
        self.run_button.setProperty("primary", True)
        self.run_button.clicked.connect(self.run_diagnosis)
        self.report_button = QPushButton("Generate report")
        self.report_button.clicked.connect(self.generate_report)
        self.report_button.setEnabled(False)
        self.open_button = QPushButton("Open report")
        self.open_button.clicked.connect(self.open_report)
        self.open_button.setEnabled(False)
        for w in (self.overall, self.report_button, self.open_button, self.run_button):
            header.action_row.addWidget(w)
        layout.addWidget(header)

        self.status = QLabel("Run a diagnosis after connecting a device.")
        self.status.setObjectName("PageSubtitle")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.recs_card = QFrame()
        self.recs_card.setObjectName("HeroCard")
        recs_layout = QVBoxLayout(self.recs_card)
        recs_layout.setContentsMargins(20, 16, 20, 16)
        recs_layout.addWidget(caps_label("Recommended next steps", "PageEyebrow", 3))
        self.recs_text = QLabel()
        self.recs_text.setWordWrap(True)
        recs_layout.addWidget(self.recs_text)
        self.recs_card.setVisible(False)
        layout.addWidget(self.recs_card)

        layout.addWidget(caps_label("Findings"))
        self.findings_box = QVBoxLayout()
        self.findings_box.setSpacing(8)
        layout.addLayout(self.findings_box)
        layout.addStretch(1)

    def set_outcome(self, outcome: RefreshOutcome) -> None:
        """Remember the latest refresh (diagnosis runs on demand)."""
        self._outcome = outcome

    @property
    def result(self) -> DiagnosticResult | None:
        """The latest diagnosis."""
        return self._result

    def run_diagnosis(self) -> DiagnosticResult | None:
        """Diagnose the latest refresh and render the findings."""
        if self._outcome is None:
            self.status.setText("Waiting for the first device scan…")
            return None
        result = self._ctx.diagnostics_service.run(self._outcome, self._ctx.tools)
        self._result = result
        while self.findings_box.count():
            item = self.findings_box.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().deleteLater()  # type: ignore[union-attr]
        for finding in sorted(result.findings, key=lambda f: -f.severity):
            self.findings_box.addWidget(FindingCard(finding))
        page_layout = self.layout()
        if page_layout is not None:
            page_layout.activate()
        self.adjustSize()
        worst = result.worst
        self.overall.update_badge(f"OVERALL · {worst.label.upper()}", SEVERITY_TONE[worst])
        recs = result.recommendations
        self.recs_text.setText("\n".join(f"{n}.  {r}" for n, r in enumerate(recs, 1)))
        self.recs_card.setVisible(bool(recs))
        self.status.setText(
            f"{len(result.findings)} finding(s) at {result.created_at[11:19]} UTC for "
            f"{len(result.identities)} identified device(s)."
        )
        self.report_button.setEnabled(True)
        return result

    def generate_report(self) -> Path | None:
        """Write JSON + HTML reports for the latest diagnosis."""
        if self._result is None:
            return None
        try:
            _, html_path = self._ctx.report_generator.write(self._result)
        except (OSError, DatabaseError) as exc:
            self.status.setText(f"Report not written: {exc}")
            return None
        self._last_report = html_path
        self.open_button.setEnabled(True)
        self.status.setText(f"Report saved: {html_path}")
        return html_path

    def open_report(self) -> None:
        """Open the last report in the default browser."""
        if self._last_report is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._last_report)))
