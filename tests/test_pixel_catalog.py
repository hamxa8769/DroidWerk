"""Pixel firmware catalog: parsing, device filtering, terms gate and verified download."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path

import pytest

from app.core.cancellation import CancelToken, ProgressCallback
from app.firmware.pixel_catalog import (
    FirmwareKind,
    PixelCatalog,
    PixelCatalogError,
    TermsNotAcceptedError,
    parse_catalog,
)

SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64

FACTORY_HTML = f"""
<h2 class="devsite" id="panther">Factory Images for Pixel 7</h2>
<table><thead><th>Version</th><th>Flash</th><th>Download</th><th>SHA-256</th></thead>
<tr id="pantherup1a"><td>14.0.0 (UP1A.231005.007, Oct 2023)</td>
<td><a href="https://flash.android.com/build/1?target=panther">Flash</a></td>
<td><a href="https://dl.google.com/dl/android/aosp/panther-up1a.231005.007-factory-11112222.zip">Link</a></td>
<td>{SHA_A}</td></tr>
<tr id="pantherup1b"><td>14.0.0 (UP1A.231105.001, Nov 2023)</td>
<td><a href="https://flash.android.com/build/2?target=panther">Flash</a></td>
<td><a href="https://dl.google.com/dl/android/aosp/panther-up1a.231105.001-factory-33334444.zip">Link</a></td>
<td>{SHA_B}</td></tr>
</table>
<h2 id="cheetah">Factory Images for Pixel 7 Pro</h2>
<table><tr id="cheetahup1a"><td>14.0.0 (UP1A.231005.007, Oct 2023)</td>
<td><a href="https://flash.android.com/build/3?target=cheetah">Flash</a></td>
<td><a href="https://dl.google.com/dl/android/aosp/cheetah-up1a.231005.007-factory-55556666.zip">Link</a></td>
<td>{SHA_C}</td></tr></table>
"""

OTA_HTML = f"""
<h2 id="panther">Full OTA Images for Pixel 7</h2>
<table><thead><th>Version</th><th>Download</th><th>SHA-256</th></thead>
<tr id="pantherup1a"><td>14.0.0 (UP1A.231005.007, Oct 2023)</td>
<td><a href="https://dl.google.com/dl/android/aosp/panther-ota-up1a.231005.007-77778888.zip">Link</a></td>
<td>{SHA_A}</td></tr></table>
"""


class FakeHttp:
    def __init__(self, content: bytes) -> None:
        self._content = content

    def get_json(self, url: str, headers: dict[str, str]) -> object:  # pragma: no cover
        raise AssertionError

    def get_text(self, url: str, headers: dict[str, str]) -> str:  # pragma: no cover
        raise AssertionError

    def download(
        self,
        url: str,
        headers: dict[str, str],
        target: Path,
        progress: ProgressCallback | None,
        cancel: CancelToken | None,
    ) -> None:
        target.write_bytes(self._content)


def test_parse_factory_catalog() -> None:
    images = parse_catalog(FACTORY_HTML, FirmwareKind.FACTORY)
    assert len(images) == 3
    panther = [i for i in images if i.codename == "panther"]
    assert len(panther) == 2
    first = panther[0]
    assert first.device == "Pixel 7"
    assert first.build == "UP1A.231005.007"
    assert first.kind is FirmwareKind.FACTORY
    assert first.file_name == "panther-up1a.231005.007-factory-11112222.zip"
    assert first.sha256 == SHA_A


def test_parse_ota_catalog() -> None:
    images = parse_catalog(OTA_HTML, FirmwareKind.OTA)
    assert len(images) == 1
    assert images[0].codename == "panther"
    assert images[0].kind is FirmwareKind.OTA
    assert "panther-ota-" in images[0].url


def test_images_for_filters_by_codename() -> None:
    catalog = PixelCatalog(http=FakeHttp(b""), page_fetch=lambda _url: FACTORY_HTML)
    images = catalog.images_for("panther", FirmwareKind.FACTORY, accepted_terms=True)
    assert {i.codename for i in images} == {"panther"}
    assert catalog.images_for("cheetah", FirmwareKind.FACTORY, True)[0].device == "Pixel 7 Pro"


def test_images_for_requires_terms() -> None:
    catalog = PixelCatalog(http=FakeHttp(b""), page_fetch=lambda _url: FACTORY_HTML)
    with pytest.raises(TermsNotAcceptedError):
        catalog.images_for("panther", FirmwareKind.FACTORY, accepted_terms=False)


def test_download_verifies_sha256(tmp_path: Path) -> None:
    content = b"pretend firmware zip"
    sha = hashlib.sha256(content).hexdigest()
    catalog = PixelCatalog(http=FakeHttp(content), page_fetch=lambda _url: FACTORY_HTML)
    images = catalog.images_for("panther", FirmwareKind.FACTORY, True)
    good = replace(images[0], sha256=sha)
    out = catalog.download(good, tmp_path)
    assert out.read_bytes() == content
    assert out.name == good.file_name
    assert not list(tmp_path.glob("*.part"))


def test_download_rejects_mismatch(tmp_path: Path) -> None:
    catalog = PixelCatalog(http=FakeHttp(b"wrong"), page_fetch=lambda _url: FACTORY_HTML)
    image = catalog.images_for("panther", FirmwareKind.FACTORY, True)[
        0
    ]  # sha is SHA_A, won't match
    with pytest.raises(PixelCatalogError, match="SHA-256"):
        catalog.download(image, tmp_path)
    assert not list(tmp_path.glob("*"))
