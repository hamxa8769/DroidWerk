"""Boot-state diagnostics: bootloop detection, boot modes and verified-boot state.

:class:`BootMonitor` keeps a short timeline of connection events per device serial. A device
that repeatedly disappears and reappears without ever finishing boot is reported as a
suspected bootloop.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from app.core.android_service import AndroidIdentity
from app.diagnostics import Category, Finding, Severity

BOOTLOOP_WINDOW_S = 300.0
BOOTLOOP_MIN_CYCLES = 3


@dataclass(frozen=True)
class ConnectionEvent:
    """A device appearing or disappearing at a point in time."""

    serial: str
    appeared: bool
    timestamp: float
    boot_completed: bool | None = None


class BootMonitor:
    """Collect connection events to recognise reconnect cycles."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, max_events: int = 500) -> None:
        self._clock = clock
        self._events: deque[ConnectionEvent] = deque(maxlen=max_events)
        self._present: dict[str, AndroidIdentity] = {}

    def observe(self, identities: tuple[AndroidIdentity, ...]) -> None:
        """Record appearances and disappearances since the last observation."""
        now = self._clock()
        current = {i.serial: i for i in identities}
        for serial, identity in current.items():
            if serial not in self._present:
                self._events.append(ConnectionEvent(serial, True, now, identity.boot_completed))
        for serial in self._present:
            if serial not in current:
                self._events.append(ConnectionEvent(serial, False, now))
        self._present = current

    def reconnect_cycles(self, serial: str, window: float = BOOTLOOP_WINDOW_S) -> int:
        """Number of disappear→reappear cycles for ``serial`` within ``window`` seconds."""
        cutoff = self._clock() - window
        cycles = 0
        gone = False
        for event in self._events:
            if event.serial != serial or event.timestamp < cutoff:
                continue
            if not event.appeared:
                gone = True
            elif gone:
                cycles += 1
                gone = False
        return cycles

    def ever_completed_boot(self, serial: str) -> bool:
        """True if the device reported ``sys.boot_completed=1`` in any recorded event."""
        return any(e.serial == serial and e.boot_completed for e in self._events)

    def events(self) -> list[ConnectionEvent]:
        """All recorded events (oldest first)."""
        return list(self._events)


def diagnose_boot(
    identities: tuple[AndroidIdentity, ...], monitor: BootMonitor | None = None
) -> list[Finding]:
    """Findings about each identified device's boot state."""
    findings: list[Finding] = []
    for identity in identities:
        name = identity.display_name
        if monitor is not None:
            cycles = monitor.reconnect_cycles(identity.serial)
            if cycles >= BOOTLOOP_MIN_CYCLES and not monitor.ever_completed_boot(identity.serial):
                findings.append(
                    Finding(
                        "boot.loop_suspected",
                        f"Bootloop suspected: {name}",
                        Severity.CRITICAL,
                        Category.SOFTWARE,
                        f"The device reconnected {cycles} times in {BOOTLOOP_WINDOW_S / 60:.0f} "
                        "minutes without finishing boot.",
                        "Boot to recovery and try 'Reboot system now'. If it persists, apply the "
                        "official OTA or factory image for this exact model, or contact service. A "
                        "factory reset may be needed (data loss).",
                    )
                )
        if identity.source == "fastboot":
            findings.append(
                Finding(
                    "boot.fastboot_mode",
                    f"{name} is in {identity.state} mode",
                    Severity.INFO,
                    Category.INFORMATION,
                    "The device is in its bootloader. This is normal when entered on purpose.",
                    "Use Flash & Recovery → Reboot to system to leave fastboot mode.",
                )
            )
            continue
        if identity.state == "recovery":
            findings.append(
                Finding(
                    "boot.recovery_mode",
                    f"{name} is in recovery mode",
                    Severity.INFO,
                    Category.INFORMATION,
                    "The device is in recovery. If it boots here by itself every time, the system "
                    "partition may be damaged.",
                    "Select 'Reboot system now'. If it always returns to recovery, apply the "
                    "official "
                    "OTA package for this model.",
                )
            )
        if identity.boot_completed is False:
            findings.append(
                Finding(
                    "boot.not_completed",
                    f"{name} has not finished booting",
                    Severity.WARNING,
                    Category.SOFTWARE,
                    "ADB is reachable but Android reports sys.boot_completed=0.",
                    "Wait two minutes. If it never completes, treat it as a boot failure and use "
                    "recovery mode.",
                )
            )
        state = (identity.verified_boot_state or "").lower()
        if state == "red":
            findings.append(
                Finding(
                    "boot.verified_red",
                    f"Verified boot failed on {name}",
                    Severity.CRITICAL,
                    Category.SOFTWARE,
                    "Android Verified Boot reports RED: system software is corrupt or not trusted.",
                    "Restore the official firmware for this exact model with the manufacturer's "
                    "tool "
                    "or service centre.",
                )
            )
        elif state == "orange":
            findings.append(
                Finding(
                    "boot.verified_orange",
                    f"Bootloader unlocked on {name}",
                    Severity.INFO,
                    Category.CONFIGURATION,
                    "Verified Boot state ORANGE: the bootloader is unlocked, so the software is "
                    "not "
                    "verified by the manufacturer.",
                    "Relock the bootloader only with the official firmware installed, following "
                    "the "
                    "manufacturer's documented procedure (relocking erases data).",
                )
            )
        elif state == "yellow":
            findings.append(
                Finding(
                    "boot.verified_yellow",
                    f"Custom verified-boot key on {name}",
                    Severity.INFO,
                    Category.CONFIGURATION,
                    "Verified Boot state YELLOW: the system is signed with a user-installed key.",
                )
            )
        if identity.boot_completed and state in ("green", "") and identity.state == "device":
            findings.append(
                Finding(
                    "boot.ok",
                    f"{name} booted normally",
                    Severity.OK,
                    Category.INFORMATION,
                    "Android finished booting" + (" with verified boot GREEN." if state else "."),
                )
            )
    return findings
