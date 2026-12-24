"""Find and download official Google Pixel firmware (factory images and full OTAs).

Google publishes every Pixel build on two public pages, each a table of
``version · download link · SHA-256``:

* factory images — <https://developers.google.com/android/images>
* full OTA images — <https://developers.google.com/android/ota>

Both pages sit behind Google's Terms and Conditions. DroidWerk never accepts those terms on
its own: the user ticks an "I accept" box in the UI, and only then is the acceptance cookie
sent. Downloads come straight from ``dl.google.com`` and every file is checked against the
SHA-256 the page publishes before it is added to the firmware library. No device or user data
is sent.

This module only *finds and downloads* firmware. It never flashes anything.
"""

from __future__ import annotations

import re
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from app.core.cancellation import CancelToken, ProgressCallback
from app.core.logging_config import get_logger
from app.core.updater import HttpClient, UpdateError, UrllibClient
from app.firmware.checksum import sha256_file

log = get_logger("pixel-catalog")

FACTORY_URL = "https://developers.google.com/android/images"
OTA_URL = "https://developers.google.com/android/ota"
TERMS_URL = "https://developers.google.com/android/images#legal"
_ACK_COOKIE = "devsite_wall_acks=nexus-image-tos,nexus-ota-tos"
_MAX_PAGE_BYTES = 8 * 1024 * 1024

#: Fetches a page's HTML. Injected in tests.
PageFetch = Callable[[str], str]


class FirmwareKind(StrEnum):
    """Which Google page a build comes from."""

    FACTORY = "factory"
    OTA = "ota"

    @property
    def url(self) -> str:
        """The page listing builds of this kind."""
        return FACTORY_URL if self is FirmwareKind.FACTORY else OTA_URL


class TermsNotAcceptedError(RuntimeError):
    """Raised when a catalog action is attempted before the user accepts Google's terms."""


class PixelCatalogError(RuntimeError):
    """Raised when the catalog cannot be fetched, parsed or verified."""


@dataclass(frozen=True)
class PixelImage:
    """One downloadable Pixel build."""

    codename: str
    device: str
    version: str  # the page's version cell, e.g. "14.0.0 (UP1A.231005.007, Oct 2023)"
    build: str  # the build id, e.g. "UP1A.231005.007"
    kind: FirmwareKind
    url: str
    sha256: str

    @property
    def file_name(self) -> str:
        """The download's file name."""
        return self.url.rsplit("/", 1)[-1]


_HEADER = re.compile(r'<h2[^>]*\sid="(?P<code>[a-z0-9]+)"[^>]*>(?P<name>[^<]*)</h2>')
_BUILD_IN_VERSION = re.compile(r"\(([A-Za-z0-9.]+)[,)]")


def _row_pattern(kind: FirmwareKind) -> re.Pattern[str]:
    marker = "-factory-" if kind is FirmwareKind.FACTORY else "-ota-"
    return re.compile(
        r"<tr[^>]*>\s*<td>(?P<version>[^<]*)</td>"
        r".*?href=\"(?P<url>https://dl\.google\.com/dl/android/aosp/"
        r"(?P<file>[a-z0-9_.-]+?" + re.escape(marker) + r"[a-z0-9_.-]+?\.zip))\""
        r".*?<td>\s*(?P<sha>[0-9a-f]{64})\s*</td>",
        re.DOTALL,
    )


def _device_names(html: str) -> dict[str, str]:
    names: dict[str, str] = {}
    for match in _HEADER.finditer(html):
        name = match["name"].strip()
        if " for " in name:
            name = name.split(" for ", 1)[1].strip()
        names[match["code"]] = name
    return names


def parse_catalog(html: str, kind: FirmwareKind) -> list[PixelImage]:
    """Parse a Google factory/OTA page into :class:`PixelImage` entries."""
    names = _device_names(html)
    images: list[PixelImage] = []
    for match in _row_pattern(kind).finditer(html):
        file_name = match["file"]
        codename = file_name.split("-", 1)[0]
        version = match["version"].strip()
        build_match = _BUILD_IN_VERSION.search(version)
        build = build_match.group(1) if build_match else ""
        images.append(
            PixelImage(
                codename=codename,
                device=names.get(codename, codename),
                version=version,
                build=build,
                kind=kind,
                url=match["url"],
                sha256=match["sha"].lower(),
            )
        )
    return images


def _default_page_fetch(url: str) -> str:
    """Fetch a Google firmware page over HTTPS with the terms-acceptance cookie."""
    if not url.startswith("https://"):
        raise PixelCatalogError("Only HTTPS URLs are allowed")
    request = urllib.request.Request(
        url, headers={"User-Agent": "DroidWerk", "Cookie": _ACK_COOKIE}
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return bytes(response.read(_MAX_PAGE_BYTES)).decode("utf-8", errors="replace")
    except (OSError, ValueError) as exc:
        raise PixelCatalogError(f"Could not fetch the Google firmware list: {exc}") from exc


class PixelCatalog:
    """Fetch, filter and download official Pixel firmware (after the user accepts terms).

    Args:
        http: HTTP client for the download (injected in tests).
        page_fetch: Fetches page HTML (injected in tests).
    """

    def __init__(self, http: HttpClient | None = None, page_fetch: PageFetch | None = None) -> None:
        self._http = http or UrllibClient()
        self._page_fetch = page_fetch or _default_page_fetch

    def images_for(
        self, codename: str, kind: FirmwareKind, accepted_terms: bool
    ) -> list[PixelImage]:
        """Builds for ``codename`` of ``kind``. Requires the user to have accepted terms."""
        if not accepted_terms:
            raise TermsNotAcceptedError(
                "Google's Terms and Conditions must be accepted before downloading firmware."
            )
        code = codename.strip().lower()
        if not code:
            return []
        html = self._page_fetch(kind.url)
        return [img for img in parse_catalog(html, kind) if img.codename == code]

    def download(
        self,
        image: PixelImage,
        dest_dir: Path,
        progress: ProgressCallback | None = None,
        cancel: CancelToken | None = None,
    ) -> Path:
        """Download ``image`` to ``dest_dir`` and verify its SHA-256. Returns the file path.

        Raises:
            PixelCatalogError: on a network failure or checksum mismatch.
        """
        dest_dir.mkdir(parents=True, exist_ok=True)
        target = dest_dir / image.file_name
        partial = target.with_name(target.name + ".part")
        try:
            self._http.download(image.url, {"User-Agent": "DroidWerk"}, partial, progress, cancel)
            digest = sha256_file(partial, cancel=cancel)
        except UpdateError as exc:
            partial.unlink(missing_ok=True)
            raise PixelCatalogError(str(exc)) from exc
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
        if digest != image.sha256:
            partial.unlink(missing_ok=True)
            raise PixelCatalogError(
                "The download does not match Google's published SHA-256: not saved."
            )
        partial.replace(target)
        log.info(
            "Pixel firmware downloaded",
            extra={"ctx": {"codename": image.codename, "build": image.build, "kind": image.kind}},
        )
        return target
