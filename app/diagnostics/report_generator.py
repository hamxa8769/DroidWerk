"""Diagnostic reports as JSON (machine-readable) and HTML (branded, printable).

Reports contain only masked device identifiers and the same redaction as the logs.
"""

from __future__ import annotations

import html
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app import APP_NAME, __version__
from app.core.android_service import AndroidIdentity
from app.core.logging_config import SENSITIVE_VALUES, SensitiveValueRegistry
from app.database.repositories import DiagnosticRepository
from app.diagnostics import Finding, Severity, recommendations

_SEVERITY_COLORS = {
    Severity.OK: "#22C55E",
    Severity.INFO: "#22D3EE",
    Severity.WARNING: "#F97316",
    Severity.CRITICAL: "#EF4444",
}


@dataclass(frozen=True)
class DiagnosticResult:
    """Findings from one diagnosis run."""

    findings: tuple[Finding, ...]
    identities: tuple[AndroidIdentity, ...] = ()
    created_at: str = field(
        default_factory=lambda: datetime.now(tz=UTC).isoformat(timespec="seconds")
    )

    @property
    def worst(self) -> Severity:
        """Highest severity among findings (OK when there are none)."""
        return max((f.severity for f in self.findings), default=Severity.OK)

    @property
    def recommendations(self) -> list[str]:
        """De-duplicated next steps, worst first."""
        return recommendations(list(self.findings))


def _device_summary(identity: AndroidIdentity) -> dict[str, Any]:
    return {
        "device": identity.display_name,
        "identifier": identity.masked_serial,
        "source": identity.source,
        "state": identity.state,
        "manufacturer": identity.manufacturer,
        "model": identity.model,
        "codename": identity.codename,
        "android_version": identity.android_version,
        "build": identity.build_display or identity.build_id,
        "security_patch": identity.security_patch,
        "chipset": identity.chipset,
        "baseband": identity.baseband,
        "verified_boot_state": identity.verified_boot_state,
        "bootloader_unlocked": identity.bootloader_unlocked,
    }


class ReportGenerator:
    """Write reports into ``data/reports`` and record them in the database."""

    def __init__(
        self,
        reports_dir: Path,
        repository: DiagnosticRepository,
        registry: SensitiveValueRegistry | None = None,
    ) -> None:
        self._dir = reports_dir
        self._repo = repository
        self._registry = registry if registry is not None else SENSITIVE_VALUES

    def build(self, result: DiagnosticResult) -> dict[str, Any]:
        """The report as a dictionary (already redacted)."""
        payload = {
            "generator": f"{APP_NAME} {__version__}",
            "created_at": result.created_at,
            "overall": result.worst.label,
            "devices": [_device_summary(i) for i in result.identities],
            "findings": [f.to_dict() for f in sorted(result.findings, key=lambda f: -f.severity)],
            "recommendations": result.recommendations,
            "notes": [
                "Identifiers are hashed. IMEI and account data are never collected.",
                "Hardware assessments are indications only; confirm with an authorised service.",
            ],
        }
        return json.loads(self._registry.redact(json.dumps(payload, ensure_ascii=False)))

    def write(self, result: DiagnosticResult, device_id: int | None = None) -> tuple[Path, Path]:
        """Write JSON and HTML files, record the report, and return both paths."""
        self._dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(tz=UTC).strftime("%Y%m%d-%H%M%S-%f")[:-3]
        report = self.build(result)
        json_path = self._dir / f"diagnostic-{stamp}.json"
        html_path = self._dir / f"diagnostic-{stamp}.html"
        json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        html_path.write_text(render_html(report), encoding="utf-8")
        self._repo.add(device_id, "diagnosis", str(html_path))
        return json_path, html_path


def render_html(report: dict[str, Any]) -> str:
    """Self-contained dark HTML rendering of a report dictionary."""
    e = html.escape

    def color(sev: str) -> str:
        return _SEVERITY_COLORS[Severity[sev.upper()]]

    devices = (
        "".join(
            "<div class='card'><h3>{}</h3><table>{}</table></div>".format(
                e(str(d["device"])),
                "".join(
                    f"<tr><th>{e(k.replace('_', ' '))}</th><td>{e(str(v))}</td></tr>"
                    for k, v in d.items()
                    if v not in (None, "") and k != "device"
                ),
            )
            for d in report["devices"]
        )
        or "<p class='muted'>No identified device.</p>"
    )
    findings = "".join(
        f"<div class='finding' style='border-left-color:{color(f['severity'])}'>"
        f"<div class='sev' style='color:{color(f['severity'])}'>{e(f['severity'].upper())} · "
        f"{e(f['category'])}</div><h4>{e(f['title'])}</h4><p>{e(f['detail'])}</p>"
        + (f"<p class='rec'>→ {e(f['recommendation'])}</p>" if f["recommendation"] else "")
        + "</div>"
        for f in report["findings"]
    )
    recs = "".join(f"<li>{e(r)}</li>" for r in report["recommendations"]) or "<li>None</li>"
    notes = "".join(f"<li>{e(n)}</li>" for n in report["notes"])
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>DroidWerk diagnostic report</title>
<style>
body{{background:#07090D;color:#E6EDF5;font-family:"Segoe UI",Inter,Arial,sans-serif;margin:0;padding:40px;}}
.wrap{{max-width:920px;margin:auto}} h1{{margin:0;font-weight:600}} .eyebrow{{color:#F59E0B;letter-spacing:3px;font-size:12px;font-weight:700}}
.muted{{color:#8B98AB}} .card{{background:#101722;border:1px solid #1E2A3A;border-radius:12px;padding:16px 20px;margin:12px 0}}
table{{border-collapse:collapse}} th{{text-align:left;color:#8B98AB;font-weight:600;padding:3px 18px 3px 0;text-transform:capitalize}}
.finding{{background:#101722;border:1px solid #1E2A3A;border-left:4px solid;border-radius:10px;padding:12px 18px;margin:10px 0}}
.finding h4{{margin:4px 0}} .finding p{{margin:4px 0;color:#C9D4E0}} .sev{{font-size:11px;font-weight:700;letter-spacing:1px}}
.rec{{color:#F59E0B !important}} .badge{{display:inline-block;padding:3px 10px;border-radius:10px;font-weight:700;font-size:12px}}
@media print{{body{{background:#fff;color:#000}} .card,.finding{{background:#fff}}}}
</style></head><body><div class="wrap">
<div class="eyebrow">DROIDWERK · DIAGNOSTIC REPORT</div>
<h1>Device diagnosis</h1>
<p class="muted">{e(report["generator"])} · {e(report["created_at"])} UTC · overall
<span class="badge" style="background:{color(report["overall"])}22;color:{color(report["overall"])}">{e(report["overall"].upper())}</span></p>
<h2>Devices</h2>{devices}
<h2>Findings</h2>{findings}
<h2>Recommended next steps</h2><ol>{recs}</ol>
<h2>Notes</h2><ul class="muted">{notes}</ul>
</div></body></html>
"""
