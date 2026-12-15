"""Metadata extraction for documented firmware package formats (read-only).

Supported formats:

* **Google factory image** (developers.google.com/android/images): a zip with
  ``flash-all.sh``/``flash-all.bat`` and a nested ``image-<device>-<build>.zip`` whose
  ``android-info.txt`` lists ``require board=…`` and bootloader/baseband requirements.
* **Android OTA package** (AOSP ``ota_from_target_files``): a zip with
  ``META-INF/com/android/metadata`` key/value pairs (``pre-device``, ``post-build``,
  ``post-timestamp``, ``ota-type`` …).
* **Samsung Odin package** (``AP_``/``BL_``/``CP_``/``CSC_``/``HOME_CSC_`` ``.tar`` or
  ``.tar.md5``): the component type comes from the file name, and integrity comes from the
  embedded MD5. The version string is a file-name *hint*.
* **Generic**: anything else. DroidWerk stores and hashes it but extracts no metadata.

Nothing inside a package is ever executed. Only small metadata files are read, and their
size is capped.
"""

from __future__ import annotations

import re
import tarfile
import zipfile
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

MAX_METADATA_BYTES = 64 * 1024


class PackageFormat(StrEnum):
    """Recognised package families."""

    GOOGLE_FACTORY = "google_factory"
    ANDROID_OTA = "android_ota"
    SAMSUNG_ODIN = "samsung_odin"
    GENERIC = "generic"


class DataImpact(StrEnum):
    """What installing the package is documented to do to user data."""

    WIPES = "wipes"
    PRESERVES = "preserves"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class FirmwareMetadata:
    """Facts read from a package. Fields the package does not state stay ``None``."""

    format: PackageFormat
    manufacturer: str | None = None
    devices: tuple[str, ...] = ()
    version: str | None = None
    android_version: str | None = None
    timestamp: int | None = None
    security_patch: str | None = None
    ota_type: str | None = None
    component: str | None = None
    data_impact: DataImpact = DataImpact.UNKNOWN
    requirements: dict[str, str] = field(default_factory=dict)
    notes: tuple[str, ...] = ()

    @property
    def primary_device(self) -> str | None:
        """First listed device codename."""
        return self.devices[0] if self.devices else None


class PackageParseError(ValueError):
    """Raised when a file claims a known format but its metadata is malformed."""


def _read_member(zf: zipfile.ZipFile, name: str) -> str:
    info = zf.getinfo(name)
    if info.file_size > MAX_METADATA_BYTES:
        raise PackageParseError(f"{name} is unexpectedly large ({info.file_size} bytes)")
    return zf.read(name).decode("utf-8", errors="replace")


def parse_key_values(text: str) -> dict[str, str]:
    """Parse ``key=value`` lines (AOSP OTA metadata format)."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip():
            values[key.strip()] = value.strip()
    return values


def parse_android_info(text: str) -> dict[str, str]:
    """Parse ``require key=value`` lines from a factory image's ``android-info.txt``."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("require "):
            key, _, value = line[len("require ") :].partition("=")
            values[key.strip()] = value.strip()
    return values


_FINGERPRINT = re.compile(
    r"^(?P<brand>[^/]+)/(?P<product>[^/]+)/(?P<device>[^:]+):(?P<release>[^/]+)/"
    r"(?P<build_id>[^/]+)/(?P<incremental>[^:]+):(?P<type>[^/]+)/(?P<tags>.+)$"
)


def parse_fingerprint(fingerprint: str) -> dict[str, str]:
    """Split an Android build fingerprint into its documented fields (empty if malformed)."""
    match = _FINGERPRINT.match(fingerprint.strip())
    return match.groupdict() if match else {}


def _parse_ota(zf: zipfile.ZipFile) -> FirmwareMetadata:
    meta = parse_key_values(_read_member(zf, "META-INF/com/android/metadata"))
    post = parse_fingerprint(meta.get("post-build", "").split("|")[0])
    devices = tuple(d for d in meta.get("pre-device", "").split("|") if d)
    timestamp = meta.get("post-timestamp")
    ota_type = meta.get("ota-type")
    is_incremental = bool(meta.get("pre-build") or meta.get("pre-build-incremental"))
    notes = []
    if is_incremental:
        notes.append("Incremental OTA: applies only on top of the exact source build.")
    if meta.get("ota-wipe") == "yes":
        notes.append("Package metadata requests a data wipe.")
    return FirmwareMetadata(
        format=PackageFormat.ANDROID_OTA,
        manufacturer=post.get("brand"),
        devices=devices or ((post["device"],) if post.get("device") else ()),
        version=post.get("build_id") or meta.get("post-build-incremental"),
        android_version=post.get("release"),
        timestamp=int(timestamp) if timestamp and timestamp.isdigit() else None,
        security_patch=meta.get("post-security-patch-level"),
        ota_type=ota_type,
        data_impact=DataImpact.WIPES if meta.get("ota-wipe") == "yes" else DataImpact.PRESERVES,
        requirements={k: v for k, v in meta.items() if k.startswith("pre-")},
        notes=tuple(notes),
    )


def _parse_factory(zf: zipfile.ZipFile, names: list[str]) -> FirmwareMetadata:
    nested = next((n for n in names if re.search(r"(^|/)image-[^/]+\.zip$", n)), None)
    info: dict[str, str] = {}
    if nested is not None:
        with zf.open(nested) as handle, zipfile.ZipFile(handle) as inner:
            if "android-info.txt" in inner.namelist():
                info = parse_android_info(_read_member(inner, "android-info.txt"))
    folder = names[0].split("/")[0] if "/" in names[0] else ""
    device, _, build = folder.partition("-")
    devices = tuple(d for d in info.get("board", device).split("|") if d)
    return FirmwareMetadata(
        format=PackageFormat.GOOGLE_FACTORY,
        manufacturer="Google",
        devices=devices,
        version=build.upper() or None,
        component="factory image",
        data_impact=DataImpact.WIPES,
        requirements=info,
        notes=("The official flash-all script erases user data (-w).",),
    )


_ODIN_NAME = re.compile(
    r"^(?P<component>HOME_CSC|CSC|AP|BL|CP|USERDATA)_(?P<version>[A-Z0-9]+)", re.IGNORECASE
)


def _parse_odin(path: Path) -> FirmwareMetadata:
    match = _ODIN_NAME.match(path.name)
    component = match["component"].upper() if match else None
    impact = {
        "CSC": DataImpact.WIPES,
        "HOME_CSC": DataImpact.PRESERVES,
        "USERDATA": DataImpact.WIPES,
    }.get(component or "", DataImpact.UNKNOWN)
    return FirmwareMetadata(
        format=PackageFormat.SAMSUNG_ODIN,
        manufacturer="Samsung",
        version=match["version"].upper() if match else None,
        component=component,
        data_impact=impact,
        notes=(
            "Version is read from the file name (hint). Install only with Samsung's official "
            "tools or service centre.",
        ),
    )


def parse_package(path: Path) -> FirmwareMetadata:
    """Detect the format of ``path`` and extract its metadata.

    Raises:
        PackageParseError: if a known format is malformed.
        OSError: if the file cannot be read.
    """
    if zipfile.is_zipfile(path):
        try:
            with zipfile.ZipFile(path) as zf:
                names = zf.namelist()
                if "META-INF/com/android/metadata" in names:
                    return _parse_ota(zf)
                if any(re.search(r"(^|/)flash-all\.(sh|bat)$", n) for n in names):
                    return _parse_factory(zf, names)
        except (zipfile.BadZipFile, KeyError) as exc:
            raise PackageParseError(f"Corrupt zip package: {exc}") from exc
        return FirmwareMetadata(format=PackageFormat.GENERIC)

    lower = path.name.lower()
    if lower.endswith((".tar.md5", ".tar")) and _ODIN_NAME.match(path.name):
        if lower.endswith(".tar") and not tarfile.is_tarfile(path):
            raise PackageParseError("File is named like an Odin package but is not a tar archive")
        return _parse_odin(path)
    return FirmwareMetadata(format=PackageFormat.GENERIC)
