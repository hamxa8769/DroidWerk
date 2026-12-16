"""Dashboard: live device hero, workspace stats and recent sightings."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.communication.usb_vendors import VendorKind
from app.core.android_service import AndroidIdentity
from app.core.application import AppContext
from app.core.device_manager import RefreshOutcome
from app.database.database import DatabaseError
from app.ui.theme import PALETTE
from app.ui.widgets import Badge, PageHeader, PulseIndicator, StatCard, apply_glow, caps_label


class DeviceHero(QFrame):
    """Large status panel for the primary connected device."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("HeroCard")
        self.setMinimumHeight(176)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.setSpacing(26)

        self.pulse = PulseIndicator(136)
        layout.addWidget(self.pulse)

        texts = QVBoxLayout()
        texts.setSpacing(6)
        texts.addStretch(1)
        texts.addWidget(caps_label("Primary device", "PageEyebrow", 3))
        self.title = QLabel("Scanning USB bus…")
        self.title.setObjectName("HeroTitle")
        self.title.setWordWrap(True)
        texts.addWidget(self.title)
        self.meta = QLabel("Waiting for the first scan")
        self.meta.setObjectName("HeroMeta")
        texts.addWidget(self.meta)
        chips = QHBoxLayout()
        chips.setSpacing(8)
        self.state_chip = Badge("SCANNING", "info")
        self.mode_chip = Badge("MODE · —", "muted")
        self.driver_chip = Badge("DRIVER · —", "muted")
        for chip in (self.state_chip, self.mode_chip, self.driver_chip):
            chips.addWidget(chip)
        chips.addStretch(1)
        texts.addSpacing(4)
        texts.addLayout(chips)
        texts.addStretch(1)
        layout.addLayout(texts, 1)

        self.pulse.set_state("scanning")
        apply_glow(self, PALETTE["accent"], radius=48, alpha=0.18)


class DashboardPage(QWidget):
    """Overview of the connected device, workspace counts and recent activity."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._active: AndroidIdentity | None = None
        self._android_polled = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(18)

        header = PageHeader(
            "Dashboard",
            "Live overview of the USB bus, your workspace and safety state.",
            eyebrow="Workshop console",
        )
        self.mode_badge = Badge()
        header.action_row.addWidget(self.mode_badge)
        layout.addWidget(header)

        self.hero = DeviceHero()
        layout.addWidget(self.hero)

        grid = QGridLayout()
        grid.setSpacing(14)
        signal = PALETTE["signal"]
        self.cards = {
            "manufacturer": StatCard("Manufacturer", "—", "USB vendor ID · hint", "device"),
            "model": StatCard("Model", "Needs ADB", "Waiting for ADB", "device", signal),
            "chipset": StatCard("Chipset", "—", "USB vendor ID · hint", "tools"),
            "android": StatCard(
                "Android version", "Needs ADB", "Waiting for ADB", "shield", signal
            ),
            "usb": StatCard("USB bus", "—", "", "usb"),
            "firmware": StatCard("Firmware library", "—", "Imported packages", "firmware"),
            "operations": StatCard("Operations", "—", "Recorded operations", "flash"),
            "diagnostics": StatCard(
                "Diagnostics", "Not run", "Run from the Diagnostics page", "diagnostics", signal
            ),
        }
        for index, card in enumerate(self.cards.values()):
            grid.addWidget(card, index // 4, index % 4)
        layout.addLayout(grid)

        layout.addWidget(caps_label("Recent device sightings"))
        self.recent = QTableWidget(0, 4)
        self.recent.setHorizontalHeaderLabels(["DETECTED (UTC)", "MANUFACTURER", "CHIPSET", "MODE"])
        self.recent.verticalHeader().setVisible(False)
        self.recent.setShowGrid(False)
        self.recent.setAlternatingRowColors(True)
        self.recent.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.recent.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.recent.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.recent.setMinimumHeight(150)
        layout.addWidget(self.recent, 1)

        self.refresh_storage()
        self.refresh_safety()

    def refresh_safety(self) -> None:
        """Show the dry-run state in the header."""
        if self._ctx.settings.dry_run:
            self.mode_badge.update_badge("●  DRY-RUN · SAFE", "success")
        else:
            self.mode_badge.update_badge("●  LIVE MODE", "warning")

    def refresh_storage(self) -> None:
        """Reload counts and the sightings table from the database."""
        try:
            firmware = self._ctx.firmware.count()
            operations = self._ctx.operations.recent(5)
            sightings = self._ctx.devices.recent(8)
        except DatabaseError as exc:
            self.cards["firmware"].set_value("Unavailable", f"Database error: {exc}")
            return
        verified = sum(
            1 for r in self._ctx.firmware.all() if r.verification_status.value == "verified"
        )
        self.cards["firmware"].set_value(
            f"{firmware} package{'s' if firmware != 1 else ''}", f"{verified} verified"
        )
        self.cards["operations"].set_value(
            f"{len(operations)} recorded" if operations else "None yet"
        )
        self.recent.setRowCount(len(sightings))
        for row, s in enumerate(sightings):
            values = [
                s.detected_at.replace("T", "  ")[:20],
                s.manufacturer or "—",
                s.chipset or "—",
                s.connection_mode,
            ]
            for col, value in enumerate(values):
                self.recent.setItem(row, col, QTableWidgetItem(value))

    def update_scan(self, outcome: RefreshOutcome, active: AndroidIdentity | None = None) -> None:
        """Reflect a new USB scan in the hero and cards, focused on the active device."""
        self._active = active
        self._android_polled = outcome.android is not None
        scan = outcome.scan
        hero = self.hero
        usb = self.cards["usb"]
        if not scan.success:
            hero.pulse.set_state("error")
            hero.title.setText("USB discovery unavailable")
            hero.meta.setText(scan.error or "Unknown error")
            hero.state_chip.update_badge("SCAN FAILED", "danger")
            hero.mode_chip.update_badge("MODE · —", "muted")
            hero.driver_chip.update_badge("DRIVER · —", "muted")
            usb.set_value("Error", scan.error or "")
            return

        android = scan.android_devices
        usb.set_value(
            f"{len(scan.devices)} device{'s' if len(scan.devices) != 1 else ''}",
            f"{len(android)} Android candidate(s) · {scan.backend}",
        )
        if not android:
            hero.pulse.set_state("idle")
            hero.title.setText("No Android device connected")
            hero.meta.setText("Connect a phone with a data cable and unlock it")
            hero.state_chip.update_badge("STANDBY", "muted")
            hero.mode_chip.update_badge("MODE · —", "muted")
            hero.driver_chip.update_badge("DRIVER · —", "muted")
            self.cards["manufacturer"].set_value("—")
            self.cards["chipset"].set_value("—")
        else:
            first = android[0]
            vendor = first.vendor
            extra = f"   +{len(android) - 1} more" if len(android) > 1 else ""
            hero.pulse.set_state("connected")
            hero.title.setText(first.name)
            hero.meta.setText(f"VID:PID {first.vid_pid}{extra}")
            hero.state_chip.update_badge("CONNECTED", "success")
            hero.mode_chip.update_badge(f"MODE · {first.mode_hint.value.upper()} (HINT)", "info")
            driver_ok = first.driver_state == "OK"
            hero.driver_chip.update_badge(
                f"DRIVER · {first.driver_state.upper()}", "success" if driver_ok else "warning"
            )
            oem = vendor.name if vendor and vendor.kind is VendorKind.OEM else "Unknown"
            chip = vendor.name if vendor and vendor.kind is VendorKind.CHIPSET else "Unknown"
            self.cards["manufacturer"].set_value(oem)
            self.cards["chipset"].set_value(chip)
        self._apply_identity(self._active)
        if outcome.recorded:
            self.refresh_storage()

    def set_active(self, identity: AndroidIdentity | None) -> None:
        """Re-apply the confirmed-identity overlay when the active device changes."""
        self._active = identity
        self._apply_identity(identity)

    def show_diagnosis(self, worst: str, count: int, top: str | None) -> None:
        """Show the latest automatic diagnosis on the Diagnostics card."""
        self.cards["diagnostics"].set_value(
            f"{worst.capitalize()} · {count} finding{'s' if count != 1 else ''}",
            top or "No action needed",
        )

    def _apply_identity(self, active: AndroidIdentity | None) -> None:
        """Overlay the active device's confirmed ADB/Fastboot facts on the hero and cards."""
        model, android = self.cards["model"], self.cards["android"]
        if active is None:
            note = (
                "Install SDK Platform-Tools (see Settings)"
                if not self._android_polled
                else "Enable USB debugging to confirm"
            )
            model.set_value("Needs ADB", note)
            android.set_value("Needs ADB", note)
            return

        best = active
        hero = self.hero
        hero.pulse.set_state("connected")
        hero.title.setText(best.display_name)
        meta = [best.codename, best.build_display or best.build_id or best.bootloader_version]
        hero.meta.setText("  ·  ".join(m for m in meta if m) or best.masked_serial)
        tone = (
            "success"
            if best.state in ("device", "fastboot", "fastbootd", "recovery")
            else "warning"
        )
        hero.state_chip.update_badge(f"{best.source.upper()} · {best.state.upper()}", tone)
        hero.mode_chip.update_badge(
            "IDENTITY · CONFIRMED" if best.model else "IDENTITY · PARTIAL",
            "success" if best.model else "warning",
        )
        if best.guidance:
            hero.meta.setText(best.guidance)

        source = f"Confirmed via {best.source.upper()}"
        if best.model:
            model.set_value(best.model, source)
        if best.manufacturer or best.brand:
            self.cards["manufacturer"].set_value(best.manufacturer or best.brand or "—", source)
        if best.android_version:
            patch = f" · patch {best.security_patch}" if best.security_patch else ""
            android.set_value(f"Android {best.android_version}", f"SDK {best.sdk}{patch}")
        elif best.source == "fastboot":
            android.set_value("In bootloader", "Android version not readable in fastboot")
        if best.chipset:
            self.cards["chipset"].set_value(best.chipset, source)
