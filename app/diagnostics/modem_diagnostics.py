"""Read-only modem diagnostics.

Only Android system properties are read (baseband version, SIM state, network type). The IMEI
is **not** read: Android restricts it to privileged apps, and DroidWerk never reads, stores or
changes device identity numbers. EFS (modem calibration) integrity cannot be checked without
manufacturer service tools, and the report says so instead of guessing.
"""

from __future__ import annotations

from app.core.android_service import AndroidIdentity
from app.diagnostics import Category, Finding, Severity

_SIM_STATES = {
    "ABSENT": ("No SIM card detected", Severity.INFO),
    "PIN_REQUIRED": ("SIM is locked with a PIN", Severity.INFO),
    "PUK_REQUIRED": ("SIM requires the PUK code", Severity.WARNING),
    "NETWORK_LOCKED": ("Device is network (carrier) locked", Severity.INFO),
    "NOT_READY": ("SIM not ready", Severity.INFO),
    "READY": ("SIM ready", Severity.OK),
    "LOADED": ("SIM ready", Severity.OK),
    "PERM_DISABLED": ("SIM permanently disabled", Severity.WARNING),
    "CARD_IO_ERROR": ("SIM card I/O error", Severity.WARNING),
}


def diagnose_modem(identities: tuple[AndroidIdentity, ...]) -> list[Finding]:
    """Findings about baseband and SIM for devices reachable over adb."""
    findings: list[Finding] = []
    for identity in identities:
        if identity.source != "adb" or identity.state != "device":
            continue
        name = identity.display_name
        baseband = (identity.baseband or "").strip()
        if not baseband:
            findings.append(
                Finding(
                    "modem.no_baseband",
                    f"No baseband reported on {name}",
                    Severity.INFO,
                    Category.INFORMATION,
                    "The device reports no baseband version. This is normal for Wi-Fi-only "
                    "devices.",
                )
            )
        elif baseband.lower() in ("unknown", "null"):
            findings.append(
                Finding(
                    "modem.baseband_unknown",
                    f"Baseband unknown on {name}",
                    Severity.WARNING,
                    Category.SOFTWARE,
                    "The modem firmware did not report a version. This can follow a failed update "
                    "or "
                    "a modem/EFS problem.",
                    "Install the latest official firmware for this exact model. If calls and "
                    "mobile "
                    "data still fail, contact the manufacturer's service centre: EFS repair "
                    "requires "
                    "authorised tools.",
                )
            )
        else:
            findings.append(
                Finding(
                    "modem.baseband",
                    f"Baseband {baseband}",
                    Severity.OK,
                    Category.INFORMATION,
                    f"Modem firmware reports version {baseband}.",
                )
            )
        sims = [s.strip().upper() for s in (identity.sim_state or "").split(",") if s.strip()]
        for index, sim in enumerate(sims, start=1):
            title, severity = _SIM_STATES.get(sim, (f"SIM state {sim}", Severity.INFO))
            slot = f" (slot {index})" if len(sims) > 1 else ""
            findings.append(
                Finding(
                    f"modem.sim_{sim.lower()}",
                    title + slot,
                    severity,
                    Category.INFORMATION,
                    f"gsm.sim.state reports {sim}"
                    + (
                        f"; network type {identity.network_type}." if identity.network_type else "."
                    ),
                    "Contact the carrier for PUK or network-unlock codes."
                    if sim in ("PUK_REQUIRED", "NETWORK_LOCKED")
                    else "",
                )
            )
        findings.append(
            Finding(
                "modem.identity_not_read",
                "IMEI is not read",
                Severity.INFO,
                Category.INFORMATION,
                "DroidWerk never reads or changes IMEI or modem identity. To view it, dial *#06# "
                "or "
                "open Settings → About phone on the device. EFS integrity checks need manufacturer "
                "service tools.",
            )
        )
    return findings
