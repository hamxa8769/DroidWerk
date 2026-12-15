"""Confirmed Android device identification over ADB and Fastboot.

USB discovery only gives *hints*. This service asks the device itself (read-only) and turns
the answers into :class:`AndroidIdentity` records whose fields come straight from the device.
Nothing is guessed: a field the device did not report stays ``None``.

Properties are read once per connection and cached, so polling every few seconds only runs
the cheap ``adb devices`` / ``fastboot devices`` listing.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from app.communication.adb_manager import AdbDevice, AdbManager, AdbState
from app.communication.fastboot_manager import FastbootDevice, FastbootManager
from app.communication.platform_tools import PlatformToolError, PlatformTools
from app.core.logging_config import get_logger, mask_identifier

log = get_logger("android")


@dataclass(frozen=True)
class AndroidIdentity:
    """Facts about one device as reported by adb or fastboot.

    ``serial`` is personal data: it is registered for log redaction and shown masked.
    """

    serial: str
    source: str  # "adb" or "fastboot"
    state: str  # adb state, or "fastboot" / "fastbootd"
    manufacturer: str | None = None
    brand: str | None = None
    model: str | None = None
    codename: str | None = None
    android_version: str | None = None
    sdk: str | None = None
    build_id: str | None = None
    build_display: str | None = None
    security_patch: str | None = None
    chipset: str | None = None
    baseband: str | None = None
    bootloader_version: str | None = None
    bootloader_unlocked: bool | None = None
    current_slot: str | None = None
    build_utc: int | None = None
    boot_completed: bool | None = None
    verified_boot_state: str | None = None
    sim_state: str | None = None
    network_type: str | None = None
    error: str | None = None

    @property
    def masked_serial(self) -> str:
        """Hashed token safe to show and log."""
        return mask_identifier(self.serial, "serial")

    @property
    def display_name(self) -> str:
        """``Manufacturer Model`` or a state-based fallback."""
        maker = self.manufacturer or self.brand
        if maker and self.model:
            return (
                self.model
                if self.model.lower().startswith(maker.lower())
                else f"{maker} {self.model}"
            )
        if self.model:
            return self.model
        if self.source == "fastboot":
            return f"Device in {self.state} mode"
        return f"Android device ({self.state})"

    @property
    def guidance(self) -> str:
        """Next step for the user when identification is incomplete."""
        if self.source == "adb":
            try:
                text = AdbState(self.state).guidance
            except ValueError:
                text = ""
            if text:
                return text
        return self.error or ""

    @property
    def connection_mode(self) -> str:
        """Value stored in ``devices.connection_mode``, e.g. ``adb``, ``adb:recovery``."""
        if self.source == "fastboot":
            return self.state
        return "adb" if self.state == AdbState.DEVICE.value else f"adb:{self.state}"


def _int_or_none(value: str | None) -> int | None:
    return int(value) if value and value.strip().isdigit() else None


def chipset_from_props(props: dict[str, str]) -> str | None:
    """Best documented chipset description: ``ro.soc.*`` (Android 12+) or the board platform."""
    maker = props.get("ro.soc.manufacturer")
    model = props.get("ro.soc.model")
    if maker and model:
        return f"{maker} {model}"
    platform = props.get("ro.board.platform") or props.get("ro.hardware")
    return f"platform {platform}" if platform else None


def identity_from_adb(device: AdbDevice, props: dict[str, str]) -> AndroidIdentity:
    """Build an identity from ``adb devices`` data plus allow-listed ``getprop`` values."""
    return AndroidIdentity(
        serial=device.serial,
        source="adb",
        state=device.state.value,
        manufacturer=props.get("ro.product.manufacturer"),
        brand=props.get("ro.product.brand"),
        model=props.get("ro.product.model")
        or device.attributes.get("model", "").replace("_", " ")
        or None,
        codename=props.get("ro.product.device") or device.attributes.get("device"),
        android_version=props.get("ro.build.version.release"),
        sdk=props.get("ro.build.version.sdk"),
        build_id=props.get("ro.build.id"),
        build_display=props.get("ro.build.display.id"),
        security_patch=props.get("ro.build.version.security_patch"),
        chipset=chipset_from_props(props),
        baseband=props.get("gsm.version.baseband"),
        current_slot=props.get("ro.boot.slot_suffix", "").lstrip("_") or None,
        build_utc=_int_or_none(props.get("ro.build.date.utc")),
        boot_completed=None
        if "sys.boot_completed" not in props
        else props["sys.boot_completed"] == "1",
        verified_boot_state=props.get("ro.boot.verifiedbootstate"),
        bootloader_unlocked=None
        if "ro.boot.flash.locked" not in props
        else props["ro.boot.flash.locked"] == "0",
        sim_state=props.get("gsm.sim.state"),
        network_type=props.get("gsm.network.type"),
    )


def identity_from_fastboot(device: FastbootDevice, variables: dict[str, str]) -> AndroidIdentity:
    """Build an identity from bootloader variables (no Android version is available here)."""
    unlocked = variables.get("unlocked")
    return AndroidIdentity(
        serial=device.serial,
        source="fastboot",
        state=device.mode,
        codename=variables.get("product"),
        baseband=variables.get("version-baseband"),
        bootloader_version=variables.get("version-bootloader"),
        bootloader_unlocked=None if unlocked is None else unlocked.lower() == "yes",
        current_slot=variables.get("current-slot"),
    )


@dataclass(frozen=True)
class AndroidPollResult:
    """Outcome of one ADB + Fastboot poll."""

    adb_available: bool
    fastboot_available: bool
    identities: tuple[AndroidIdentity, ...] = ()
    errors: tuple[str, ...] = ()
    arrived: tuple[AndroidIdentity, ...] = field(default=(), repr=False)

    @property
    def tools_missing(self) -> bool:
        """True when neither tool is usable."""
        return not (self.adb_available or self.fastboot_available)


class AndroidService:
    """Poll adb/fastboot and maintain a cache of identities per connected serial."""

    def __init__(self, adb: AdbManager | None, fastboot: FastbootManager | None) -> None:
        self._adb = adb
        self._fastboot = fastboot
        self._cache: dict[tuple[str, str, str], AndroidIdentity] = {}

    @classmethod
    def from_tools(cls, tools: PlatformTools, **kwargs: object) -> AndroidService:
        """Create managers for whichever tools were found. ``kwargs`` go to both managers."""
        adb = AdbManager(tools.adb.path, **kwargs) if tools.adb else None  # type: ignore[arg-type]
        fastboot = (
            FastbootManager(tools.fastboot.path, **kwargs)  # type: ignore[arg-type]
            if tools.fastboot
            else None
        )
        return cls(adb, fastboot)

    @property
    def adb(self) -> AdbManager | None:
        """The adb manager, if adb was found."""
        return self._adb

    @property
    def fastboot(self) -> FastbootManager | None:
        """The fastboot manager, if fastboot was found."""
        return self._fastboot

    def forget(self, serial: str) -> None:
        """Drop cached identities for ``serial`` so the next poll re-reads it."""
        self._cache = {k: v for k, v in self._cache.items() if k[1] != serial}

    @property
    def adb_available(self) -> bool:
        """True when an adb manager is configured."""
        return self._adb is not None

    @property
    def fastboot_available(self) -> bool:
        """True when a fastboot manager is configured."""
        return self._fastboot is not None

    def poll(self) -> AndroidPollResult:
        """List devices, read properties for newly seen ones, and return all identities."""
        errors: list[str] = []
        current: dict[tuple[str, str, str], AndroidIdentity] = {}

        if self._adb is not None:
            try:
                for device in self._adb.list_devices():
                    key = ("adb", device.serial, device.state.value)
                    current[key] = self._cached(key) or self._read_adb(device)
            except PlatformToolError as exc:
                errors.append(f"adb: {exc}")

        if self._fastboot is not None:
            try:
                for fb in self._fastboot.list_devices():
                    key = ("fastboot", fb.serial, fb.mode)
                    current[key] = self._cached(key) or self._read_fastboot(fb)
            except PlatformToolError as exc:
                errors.append(f"fastboot: {exc}")

        arrived = tuple(i for k, i in current.items() if k not in self._cache)
        if not errors:
            self._cache = current
        else:
            # Keep previously known devices when a listing failed, so a glitch is not a disconnect.
            self._cache = {**self._cache, **current}
            current = self._cache
        for identity in arrived:
            log.info(
                "Android device identified",
                extra={
                    "ctx": {
                        "source": identity.source,
                        "state": identity.state,
                        "model": identity.model,
                        "android": identity.android_version,
                    }
                },
            )
        for error in errors:
            log.warning("Android poll problem", extra={"ctx": {"error": error}})
        return AndroidPollResult(
            adb_available=self.adb_available,
            fastboot_available=self.fastboot_available,
            identities=tuple(current.values()),
            errors=tuple(errors),
            arrived=arrived,
        )

    def _cached(self, key: tuple[str, str, str]) -> AndroidIdentity | None:
        """Return a cached identity unless reading it failed last time (then retry)."""
        cached = self._cache.get(key)
        return cached if cached is not None and cached.error is None else None

    def _read_adb(self, device: AdbDevice) -> AndroidIdentity:
        base = identity_from_adb(device, {})
        if not device.state.can_read_properties or self._adb is None:
            return base
        try:
            return identity_from_adb(device, self._adb.get_properties(device.serial))
        except PlatformToolError as exc:
            return replace(base, error=f"Could not read properties: {exc}")

    def _read_fastboot(self, device: FastbootDevice) -> AndroidIdentity:
        base = identity_from_fastboot(device, {})
        if self._fastboot is None:
            return base
        try:
            return identity_from_fastboot(device, self._fastboot.get_variables(device.serial))
        except PlatformToolError as exc:
            return replace(base, error=f"Could not read bootloader variables: {exc}")
