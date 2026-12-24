"""Tests for the official platform-tools installer (no network)."""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

import pytest

from app.core.cancellation import CancelToken, ProgressCallback
from app.core.tools_installer import (
    ToolsInstaller,
    ToolsInstallError,
    ToolsPackage,
    parse_manifest,
)

HOST = "testos"


def _manifest(url: str, sha1: str, size: int) -> str:
    """A minimal repository2 manifest with a stable and a newer dev platform-tools build."""
    return f"""<?xml version='1.0'?>
<sdk:repository xmlns:sdk='x'>
  <channel id='channel-0'>stable</channel>
  <channel id='channel-2'>dev</channel>
  <remotePackage path='platform-tools'>
    <revision><major>40</major><minor>0</minor><micro>1</micro></revision>
    <channelRef ref='channel-2'/>
    <archives><archive>
      <complete><size>{size}</size><checksum type='sha1'>{sha1}</checksum>
      <url>{url}</url></complete>
      <host-os>{HOST}</host-os>
    </archive></archives>
  </remotePackage>
  <remotePackage path='platform-tools'>
    <revision><major>37</major><minor>0</minor><micro>3</micro></revision>
    <channelRef ref='channel-0'/>
    <archives><archive>
      <complete><size>{size}</size><checksum type='sha1'>{sha1}</checksum>
      <url>{url}</url></complete>
      <host-os>{HOST}</host-os>
    </archive></archives>
  </remotePackage>
</sdk:repository>"""


def _make_zip(path: Path) -> tuple[str, int]:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("platform-tools/adb.exe", b"fake-adb")
        zf.writestr("platform-tools/fastboot.exe", b"fake-fastboot")
    data = path.read_bytes()
    return hashlib.sha1(data).hexdigest(), len(data)


class FakeHttp:
    """Serves a fixed manifest and copies a prebuilt zip on download."""

    def __init__(self, manifest: str, zip_path: Path) -> None:
        self._manifest = manifest
        self._zip = zip_path

    def get_json(self, url: str, headers: dict[str, str]) -> object:  # pragma: no cover
        raise AssertionError("not used")

    def get_text(self, url: str, headers: dict[str, str]) -> str:  # pragma: no cover
        raise AssertionError("manifest is fetched via manifest_fetch, not get_text")

    def download(
        self,
        url: str,
        headers: dict[str, str],
        target: Path,
        progress: ProgressCallback | None,
        cancel: CancelToken | None,
    ) -> None:
        data = self._zip.read_bytes()
        target.write_bytes(data)
        if progress is not None:
            progress(len(data), len(data))


def test_parse_manifest_picks_newest_stable(tmp_path: Path) -> None:
    sha1, size = _make_zip(tmp_path / "pt.zip")
    pkg = parse_manifest(_manifest("platform-tools_r37-testos.zip", sha1, size), HOST)
    assert pkg.revision == "37.0.3"  # stable, not the newer dev 40.0.1
    assert pkg.url == "https://dl.google.com/android/repository/platform-tools_r37-testos.zip"
    assert pkg.sha1 == sha1
    assert pkg.host_os == HOST


def test_parse_manifest_no_build_for_host() -> None:
    with pytest.raises(ToolsInstallError, match="no stable platform-tools"):
        parse_manifest(_manifest("u.zip", "a" * 40, 1), "otheros")


def test_install_verifies_and_extracts(tmp_path: Path) -> None:
    src = tmp_path / "pt.zip"
    sha1, size = _make_zip(src)
    manifest = _manifest("pt.zip", sha1, size)
    http = FakeHttp(manifest, src)
    installer = ToolsInstaller(
        tmp_path / "data", http=http, host_os=HOST, manifest_fetch=lambda _u: manifest
    )
    out = installer.install()
    assert out == tmp_path / "data" / "platform-tools"
    assert (out / "adb.exe").read_bytes() == b"fake-adb"
    # The downloaded archive is cleaned up.
    assert not list((tmp_path / "data").glob("*.zip"))


def test_install_rejects_bad_sha1(tmp_path: Path) -> None:
    src = tmp_path / "pt.zip"
    _sha1, size = _make_zip(src)
    manifest = _manifest("pt.zip", "b" * 40, size)
    http = FakeHttp(manifest, src)
    installer = ToolsInstaller(
        tmp_path / "data", http=http, host_os=HOST, manifest_fetch=lambda _u: manifest
    )
    with pytest.raises(ToolsInstallError, match="SHA-1"):
        installer.install()
    assert not (tmp_path / "data" / "platform-tools").exists()
    assert not list((tmp_path / "data").glob("*.part"))


def test_install_rejects_wrong_size(tmp_path: Path) -> None:
    src = tmp_path / "pt.zip"
    sha1, size = _make_zip(src)
    manifest = _manifest("pt.zip", sha1, size + 999)
    http = FakeHttp(manifest, src)
    installer = ToolsInstaller(
        tmp_path / "data", http=http, host_os=HOST, manifest_fetch=lambda _u: manifest
    )
    with pytest.raises(ToolsInstallError, match="size"):
        installer.install()


def test_latest_stable_handles_large_manifest(tmp_path: Path) -> None:
    # Regression: the real manifest is ~450 KB; a small-body fetch truncated it and broke parsing.
    sha1, size = _make_zip(tmp_path / "pt.zip")
    filler = "<!-- " + ("x" * 200_000) + " -->"
    # Insert the filler inside the root so the XML stays valid (declaration must stay first).
    big_manifest = _manifest("pt.zip", sha1, size).replace(
        "xmlns:sdk='x'>", "xmlns:sdk='x'>" + filler, 1
    )
    assert len(big_manifest) > 64_000
    installer = ToolsInstaller(
        tmp_path / "data", host_os=HOST, manifest_fetch=lambda _u: big_manifest
    )
    assert installer.latest_stable().revision == "37.0.3"


def test_install_with_explicit_package(tmp_path: Path) -> None:
    src = tmp_path / "pt.zip"
    sha1, size = _make_zip(src)
    http = FakeHttp("<bad/>", src)  # manifest not consulted when a package is passed
    installer = ToolsInstaller(tmp_path / "data", http=http, host_os=HOST)
    pkg = ToolsPackage(
        revision="37.0.3", url="https://x/pt.zip", sha1=sha1, size=size, host_os=HOST
    )
    out = installer.install(pkg)
    assert (out / "fastboot.exe").is_file()
