"""One entry point that runs every diagnostic rule set."""

from __future__ import annotations

from app.communication.platform_tools import PlatformTools
from app.core.device_manager import RefreshOutcome
from app.diagnostics.boot_diagnostics import BootMonitor, diagnose_boot
from app.diagnostics.device_diagnostics import diagnose_connection
from app.diagnostics.modem_diagnostics import diagnose_modem
from app.diagnostics.report_generator import DiagnosticResult


class DiagnosticsService:
    """Combine connection, boot and modem diagnostics for the latest refresh."""

    def __init__(self, boot_monitor: BootMonitor) -> None:
        self._monitor = boot_monitor

    @property
    def boot_monitor(self) -> BootMonitor:
        """The connection timeline used for bootloop detection."""
        return self._monitor

    def observe(self, outcome: RefreshOutcome) -> None:
        """Feed every refresh into the boot monitor."""
        self._monitor.observe(outcome.identities)

    def run(self, outcome: RefreshOutcome, tools: PlatformTools) -> DiagnosticResult:
        """Diagnose the state captured in ``outcome``."""
        identities = outcome.identities
        findings = [
            *diagnose_connection(outcome.scan, outcome.android, tools),
            *diagnose_boot(identities, self._monitor),
            *diagnose_modem(identities),
        ]
        return DiagnosticResult(findings=tuple(findings), identities=identities)
