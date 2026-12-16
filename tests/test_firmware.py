"""Firmware checksums, package parsing, compatibility and the library service."""

from __future__ import annotations

import hashlib
import io
import tarfile
import zipfile
from pathlib import Path

import pytest

from app.core.android_service import AndroidIdentity
from app.core.cancellation import CancelToken, OperationCancelledError
from app.database.models import VerificationStatus
from app.database.repositories import FirmwareRepository
from app.firmware.checksum import (
    find_reference_sha256,
    normalize_sha256,
    sha256_file,
    verify_tar_md5,
)
from app.firmware.compatibility import CheckStatus, CompatibilityStatus, check_compatibility
from app.firmware.firmware_manager import (
    FirmwareError,
    FirmwareManager,
    ImportRequest,
    safe_segment,
)
from app.firmware.firmware_parser import (
    DataImpact,
    FirmwareMetadata,
    PackageFormat,
    PackageParseError,
    parse_fingerprint,
    parse_package,
)

OTA_METADATA = (
    "ota-type=AB\n"
    "post-build=google/panther/panther:15/AP4A.250105.002/12701944:user/release-keys\n"
    "post-timestamp=1736200000\n"
    "post-security-patch-level=2025-01-05\n"
    "pre-device=panther\n"
)


def _ota(path: Path, metadata: str = OTA_METADATA) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("META-INF/com/android/metadata", metadata)
        zf.writestr("payload.bin", b"\x00" * 1024)
    return path


def _factory(path: Path) -> Path:
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as izf:
        izf.writestr(
            "android-info.txt",
            "require board=panther\nrequire version-bootloader=cloudripper-14.5\n",
        )
        izf.writestr("boot.img", b"\x00" * 64)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(
            "panther-ap4a.250105.002/flash-all.sh", "#!/bin/sh\nfastboot -w update image.zip\n"
        )
        zf.writestr("panther-ap4a.250105.002/bootloader-panther-cloudripper-14.5.img", b"\x00")
        zf.writestr("panther-ap4a.250105.002/image-panther-ap4a.250105.002.zip", inner.getvalue())
    return path


def _odin(path: Path, corrupt: bool = False) -> Path:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        data = b"boot image data"
        info = tarfile.TarInfo("boot.img.lz4")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    tar_bytes = buf.getvalue()
    md5 = hashlib.md5(tar_bytes + (b"x" if corrupt else b"")).hexdigest()
    path.write_bytes(tar_bytes + f"{md5}  {path.name[:-4]}\n".encode())
    return path


def _identity(**kw: object) -> AndroidIdentity:
    values: dict[str, object] = {
        "serial": "S1",
        "source": "adb",
        "state": "device",
        "manufacturer": "Google",
        "codename": "panther",
    }
    values.update(kw)
    return AndroidIdentity(**values)  # type: ignore[arg-type]


# ---------------------------------------------------------------- checksum
def test_sha256_matches_hashlib(tmp_path: Path) -> None:
    f = tmp_path / "a.bin"
    f.write_bytes(b"droidwerk" * 100_000)
    seen: list[tuple[int, int]] = []
    assert (
        sha256_file(f, progress=lambda d, t: seen.append((d, t)))
        == hashlib.sha256(f.read_bytes()).hexdigest()
    )
    assert seen[-1] == (f.stat().st_size, f.stat().st_size)


def test_hash_can_be_cancelled(tmp_path: Path) -> None:
    f = tmp_path / "a.bin"
    f.write_bytes(b"x" * 10)
    token = CancelToken()
    token.cancel()
    with pytest.raises(OperationCancelledError):
        sha256_file(f, cancel=token)


@pytest.mark.parametrize("value", ["", "abc", "z" * 64, "a" * 63])
def test_bad_checksums_rejected(value: str) -> None:
    with pytest.raises(ValueError):
        normalize_sha256(value)


def test_checksum_normalisation() -> None:
    assert normalize_sha256("  SHA256:" + "AB" * 32 + " ") == "ab" * 32


def test_sidecar_reference(tmp_path: Path) -> None:
    pkg = tmp_path / "rom.zip"
    pkg.write_bytes(b"1")
    (tmp_path / "rom.zip.sha256").write_text(f"{'C' * 64}  rom.zip\n")
    assert find_reference_sha256(pkg) == "c" * 64
    assert find_reference_sha256(tmp_path / "other.zip") is None


def test_tar_md5_verification(tmp_path: Path) -> None:
    assert verify_tar_md5(_odin(tmp_path / "AP_G973FXXU9FVL1_CL1.tar.md5")) is True
    assert verify_tar_md5(_odin(tmp_path / "AP_BAD.tar.md5", corrupt=True)) is False
    plain = tmp_path / "plain.bin"
    plain.write_bytes(b"no trailer here")
    assert verify_tar_md5(plain) is None


# ---------------------------------------------------------------- parser
def test_fingerprint_parsing() -> None:
    fp = parse_fingerprint("google/panther/panther:15/AP4A.250105.002/12701944:user/release-keys")
    assert fp["brand"] == "google" and fp["device"] == "panther" and fp["release"] == "15"
    assert parse_fingerprint("garbage") == {}


def test_parse_ota(tmp_path: Path) -> None:
    meta = parse_package(_ota(tmp_path / "ota.zip"))
    assert meta.format is PackageFormat.ANDROID_OTA
    assert meta.devices == ("panther",)
    assert meta.android_version == "15"
    assert meta.version == "AP4A.250105.002"
    assert meta.timestamp == 1736200000
    assert meta.data_impact is DataImpact.PRESERVES


def test_parse_incremental_ota_notes(tmp_path: Path) -> None:
    meta = parse_package(
        _ota(
            tmp_path / "inc.zip",
            OTA_METADATA + "pre-build=google/panther/panther:15/OLD/1:user/release-keys\n",
        )
    )
    assert any("Incremental" in n for n in meta.notes)


def test_parse_factory_image(tmp_path: Path) -> None:
    meta = parse_package(_factory(tmp_path / "panther-factory.zip"))
    assert meta.format is PackageFormat.GOOGLE_FACTORY
    assert meta.manufacturer == "Google"
    assert meta.devices == ("panther",)
    assert meta.version == "AP4A.250105.002"
    assert meta.requirements["version-bootloader"] == "cloudripper-14.5"
    assert meta.data_impact is DataImpact.WIPES


def test_parse_odin(tmp_path: Path) -> None:
    meta = parse_package(_odin(tmp_path / "HOME_CSC_OXM_G973FOXM9FVL1.tar.md5"))
    assert meta.format is PackageFormat.SAMSUNG_ODIN
    assert meta.component == "HOME_CSC" and meta.data_impact is DataImpact.PRESERVES


def test_generic_and_corrupt(tmp_path: Path) -> None:
    g = tmp_path / "x.img"
    g.write_bytes(b"\x00" * 10)
    assert parse_package(g).format is PackageFormat.GENERIC
    bad = tmp_path / "AP_FAKE.tar"
    bad.write_bytes(b"not a tar")
    with pytest.raises(PackageParseError):
        parse_package(bad)


def test_oversized_metadata_refused(tmp_path: Path) -> None:
    path = tmp_path / "big.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("META-INF/com/android/metadata", "x=" + "y" * 70_000)
    with pytest.raises(PackageParseError, match="unexpectedly large"):
        parse_package(path)


# ---------------------------------------------------------------- compatibility
def _meta(**kw: object) -> FirmwareMetadata:
    values: dict[str, object] = {
        "format": PackageFormat.ANDROID_OTA,
        "manufacturer": "google",
        "devices": ("panther",),
        "timestamp": 2_000_000_000,
    }
    values.update(kw)
    return FirmwareMetadata(**values)  # type: ignore[arg-type]


def test_compatible_when_codename_matches() -> None:
    report = check_compatibility(_meta(), _identity(build_utc=1_900_000_000))
    assert report.status is CompatibilityStatus.COMPATIBLE
    assert report.downgrade is False


def test_incompatible_codename() -> None:
    report = check_compatibility(_meta(devices=("cheetah",)), _identity())
    assert report.status is CompatibilityStatus.INCOMPATIBLE


def test_unknown_without_device_or_metadata() -> None:
    assert check_compatibility(_meta(), None).status is CompatibilityStatus.UNKNOWN
    assert check_compatibility(_meta(devices=()), _identity()).status is CompatibilityStatus.UNKNOWN
    assert (
        check_compatibility(_meta(), _identity(codename=None)).status is CompatibilityStatus.UNKNOWN
    )


def test_downgrade_detected_by_timestamp_and_patch() -> None:
    report = check_compatibility(_meta(timestamp=1_000), _identity(build_utc=2_000))
    assert report.downgrade is True
    assert any("downgrade" in w.lower() for w in report.warnings)
    report = check_compatibility(
        _meta(timestamp=None, security_patch="2024-01-05"), _identity(security_patch="2025-01-05")
    )
    assert report.downgrade is True
    assert "DOWNGRADE" in report.summary


def test_manufacturer_mismatch_fails() -> None:
    report = check_compatibility(_meta(manufacturer="samsung"), _identity())
    assert report.status is CompatibilityStatus.INCOMPATIBLE
    assert any(c.name == "Manufacturer" and c.status is CheckStatus.FAIL for c in report.checks)


def test_unknown_data_impact_warns() -> None:
    report = check_compatibility(_meta(data_impact=DataImpact.UNKNOWN), _identity())
    assert any("assume it is erased" in w for w in report.warnings)


# ---------------------------------------------------------------- library service
@pytest.fixture
def manager(tmp_path: Path, db) -> FirmwareManager:  # type: ignore[no-untyped-def]
    return FirmwareManager(tmp_path / "library", FirmwareRepository(db))


def test_import_verified_with_reference(tmp_path: Path, manager: FirmwareManager) -> None:
    pkg = _ota(tmp_path / "ota.zip")
    digest = hashlib.sha256(pkg.read_bytes()).hexdigest()
    result = manager.import_package(ImportRequest(pkg, "developers.google.com", digest.upper()))
    assert result.record.verification_status is VerificationStatus.VERIFIED
    stored = Path(result.record.package_path)
    assert (
        stored.is_file()
        and stored.parent.name == "panther"
        and stored.parent.parent.name == "google"
    )
    assert pkg.is_file()  # original untouched
    assert result.reference == "user"


def test_import_rejects_mismatch_and_cleans_up(tmp_path: Path, manager: FirmwareManager) -> None:
    pkg = _ota(tmp_path / "ota.zip")
    with pytest.raises(FirmwareError, match="does not match"):
        manager.import_package(ImportRequest(pkg, "official", "0" * 64))
    assert manager.library() == []
    assert not any(p.is_file() for p in (tmp_path / "library").rglob("*"))


def test_import_without_reference_is_unverified(tmp_path: Path, manager: FirmwareManager) -> None:
    result = manager.import_package(ImportRequest(_ota(tmp_path / "ota.zip"), "official"))
    assert result.record.verification_status is VerificationStatus.UNVERIFIED
    assert any("unverified" in m for m in result.messages)


def test_import_uses_sidecar(tmp_path: Path, manager: FirmwareManager) -> None:
    pkg = _ota(tmp_path / "ota.zip")
    (tmp_path / "ota.zip.sha256").write_text(hashlib.sha256(pkg.read_bytes()).hexdigest())
    result = manager.import_package(ImportRequest(pkg, "official"))
    assert result.record.verification_status is VerificationStatus.VERIFIED
    assert result.reference == "sidecar file"


def test_import_odin_embedded_md5(tmp_path: Path, manager: FirmwareManager) -> None:
    result = manager.import_package(
        ImportRequest(_odin(tmp_path / "AP_G973FXXU9FVL1.tar.md5"), "Samsung")
    )
    assert result.record.verification_status is VerificationStatus.VERIFIED
    assert result.reference == "embedded MD5"
    with pytest.raises(FirmwareError, match="embedded MD5"):
        manager.import_package(
            ImportRequest(_odin(tmp_path / "BL_BAD.tar.md5", corrupt=True), "Samsung")
        )


def test_import_requires_source_and_rejects_duplicates(
    tmp_path: Path, manager: FirmwareManager
) -> None:
    pkg = _ota(tmp_path / "ota.zip")
    with pytest.raises(FirmwareError, match="came from"):
        manager.import_package(ImportRequest(pkg, "  "))
    manager.import_package(ImportRequest(pkg, "official"))
    copy = tmp_path / "copy.zip"
    copy.write_bytes(pkg.read_bytes())
    with pytest.raises(FirmwareError, match="already in the library"):
        manager.import_package(ImportRequest(copy, "official"))


def test_import_cancel_removes_partial(tmp_path: Path, manager: FirmwareManager) -> None:
    token = CancelToken()
    token.cancel()
    with pytest.raises(OperationCancelledError):
        manager.import_package(ImportRequest(_ota(tmp_path / "ota.zip"), "official"), cancel=token)
    assert not any((tmp_path / "library").rglob("*.part"))


def test_reverify_detects_tampering(tmp_path: Path, manager: FirmwareManager) -> None:
    result = manager.import_package(ImportRequest(_ota(tmp_path / "ota.zip"), "official"))
    assert result.record.id is not None
    assert manager.reverify(result.record.id) is VerificationStatus.UNVERIFIED
    Path(result.record.package_path).write_bytes(b"tampered")
    assert manager.reverify(result.record.id) is VerificationStatus.FAILED


def test_remove_with_and_without_file(tmp_path: Path, manager: FirmwareManager) -> None:
    a = manager.import_package(ImportRequest(_ota(tmp_path / "a.zip"), "official")).record
    b = manager.import_package(ImportRequest(_factory(tmp_path / "b.zip"), "official")).record
    assert a.id is not None and b.id is not None
    manager.remove(a.id, delete_file=False)
    assert Path(a.package_path).is_file()
    manager.remove(b.id, delete_file=True)
    assert not Path(b.package_path).exists()
    assert manager.library() == []


def test_safe_segment() -> None:
    assert safe_segment("../../etc") == "etc"
    assert safe_segment(None) == "unknown"
    assert safe_segment("Samsung Galaxy/S10") == "Samsung_Galaxy_S10"
