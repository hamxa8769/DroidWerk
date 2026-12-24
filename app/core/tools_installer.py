"""Install Google's official Android SDK Platform-Tools (``adb`` and ``fastboot``).

DroidWerk does not bundle these binaries. This installer fetches them straight from Google's
own repository, the same source the Android Studio SDK manager uses:

* The package list ``https://dl.google.com/android/repository/repository2-3.xml`` is read and
  the newest **stable** ``platform-tools`` archive for this host is selected.
* The archive is downloaded over HTTPS from ``dl.google.com``, then its size and the SHA-1
  checksum published in the manifest are both verified before anything is unpacked. A mismatch
  aborts the install and the download is deleted.
* It is extracted into ``data/platform-tools`` inside the DroidWerk folder, where the locator
  already looks. Nothing is added to ``PATH`` and no system setting is changed.

Only the official Google URLs are contacted and no device or user data is sent.
"""

from __future__ import annotations

import shutil
import sys
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.core.cancellation import CancelToken, ProgressCallback
from app.core.logging_config import get_logger
from app.core.updater import HttpClient, UpdateError, UrllibClient, safe_extract
from app.firmware.checksum import hash_stream

log = get_logger("tools-installer")

MANIFEST_URL = "https://dl.google.com/android/repository/repository2-3.xml"
REPO_BASE = "https://dl.google.com/android/repository/"
#: The manifest is ~450 KB, far larger than a small-body fetch, so it is read whole (with a cap).
MANIFEST_MAX_BYTES = 8 * 1024 * 1024

#: Fetches the manifest XML. Injected in tests.
ManifestFetch = Callable[[str], str]
STABLE_CHANNEL_NAMES = ("stable",)

#: Map ``sys.platform`` to the manifest's ``<host-os>`` value.
_HOST_OS = {"win32": "windows", "darwin": "macosx", "linux": "linux"}.get(
    sys.platform, sys.platform
)


class ToolsInstallError(RuntimeError):
    """Raised when platform-tools cannot be fetched, verified or extracted."""


@dataclass(frozen=True)
class ToolsPackage:
    """One downloadable platform-tools archive from the Google manifest."""

    revision: str
    url: str  # absolute https URL
    sha1: str
    size: int
    host_os: str


def _local(tag: str) -> str:
    """Element tag without its XML namespace."""
    return tag.rsplit("}", 1)[-1]


def _revision_key(text: str) -> tuple[int, ...]:
    return tuple(int(p) for p in text.split(".") if p.isdigit())


def parse_manifest(xml_text: str, host_os: str = _HOST_OS) -> ToolsPackage:
    """Find the newest stable ``platform-tools`` archive for ``host_os`` in the manifest.

    Raises:
        ToolsInstallError: if the manifest cannot be parsed or has no matching archive.
    """
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ToolsInstallError(f"Could not read the Google package list: {exc}") from exc

    stable_ids = {
        node.get("id")
        for node in root.iter()
        if _local(node.tag) == "channel" and (node.text or "").strip() in STABLE_CHANNEL_NAMES
    }

    candidates: list[ToolsPackage] = []
    for pkg in root.iter():
        if _local(pkg.tag) != "remotePackage" or pkg.get("path") != "platform-tools":
            continue
        children = {_local(c.tag): c for c in pkg}
        channel = children.get("channelRef")
        if channel is None or channel.get("ref") not in stable_ids:
            continue
        revision_node = children.get("revision")
        revision = _revision_text(revision_node) if revision_node is not None else ""
        archives = children.get("archives")
        if archives is None:
            continue
        for archive in archives:
            package = _archive_for_host(archive, revision, host_os)
            if package is not None:
                candidates.append(package)

    if not candidates:
        raise ToolsInstallError(
            f"Google's package list has no stable platform-tools build for {host_os}."
        )
    return max(candidates, key=lambda p: _revision_key(p.revision))


def _revision_text(revision_node: ET.Element) -> str:
    parts = {_local(c.tag): (c.text or "").strip() for c in revision_node}
    return ".".join(p for p in (parts.get("major"), parts.get("minor"), parts.get("micro")) if p)


def _archive_for_host(archive: ET.Element, revision: str, host_os: str) -> ToolsPackage | None:
    fields = {_local(c.tag): c for c in archive}
    if (fields.get("host-os") is None) or (fields["host-os"].text or "").strip() != host_os:
        return None
    complete = fields.get("complete")
    if complete is None:
        return None
    parts = {_local(c.tag): c for c in complete}
    checksum = parts.get("checksum")
    url = parts.get("url")
    size = parts.get("size")
    if checksum is None or url is None or size is None:
        return None
    if (checksum.get("type") or "").lower() != "sha1":
        return None
    try:
        size_bytes = int((size.text or "").strip())
    except ValueError:
        return None
    return ToolsPackage(
        revision=revision,
        url=REPO_BASE + (url.text or "").strip(),
        sha1=(checksum.text or "").strip().lower(),
        size=size_bytes,
        host_os=host_os,
    )


def _default_manifest_fetch(url: str) -> str:
    """Read the whole platform-tools manifest over HTTPS (it is far larger than a small body)."""
    if not url.startswith("https://"):
        raise ToolsInstallError("Only HTTPS URLs are allowed")
    request = urllib.request.Request(url, headers={"User-Agent": "DroidWerk"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return bytes(response.read(MANIFEST_MAX_BYTES)).decode("utf-8", errors="replace")
    except (OSError, ValueError) as exc:
        raise ToolsInstallError(f"Could not fetch the Google package list: {exc}") from exc


class ToolsInstaller:
    """Download, verify and unpack the official platform-tools into the data folder.

    Args:
        data_dir: DroidWerk's data folder; tools land in ``data_dir/platform-tools``.
        http: HTTP client (injected in tests).
        host_os: Manifest host value to install for (defaults to this machine).
    """

    def __init__(
        self,
        data_dir: Path,
        http: HttpClient | None = None,
        host_os: str = _HOST_OS,
        manifest_fetch: ManifestFetch | None = None,
    ) -> None:
        self._data_dir = data_dir
        self._http = http or UrllibClient()
        self._host_os = host_os
        self._manifest_fetch = manifest_fetch or _default_manifest_fetch

    @property
    def install_dir(self) -> Path:
        """Where ``adb``/``fastboot`` are installed (the locator checks this folder)."""
        return self._data_dir / "platform-tools"

    def latest_stable(self) -> ToolsPackage:
        """Fetch the manifest and return the newest stable package for this host."""
        xml_text = self._manifest_fetch(MANIFEST_URL)
        package = parse_manifest(xml_text, self._host_os)
        log.info(
            "Platform-tools package selected",
            extra={"ctx": {"revision": package.revision, "host": package.host_os}},
        )
        return package

    def install(
        self,
        package: ToolsPackage | None = None,
        progress: ProgressCallback | None = None,
        cancel: CancelToken | None = None,
    ) -> Path:
        """Download, verify and extract platform-tools. Returns the install folder.

        Raises:
            ToolsInstallError: on a network, checksum, size or extraction failure.
        """
        package = package or self.latest_stable()
        self._data_dir.mkdir(parents=True, exist_ok=True)
        archive = self._data_dir / f"platform-tools-{package.revision or 'latest'}.zip"
        partial = archive.with_name(archive.name + ".part")
        try:
            self._http.download(package.url, {"User-Agent": "DroidWerk"}, partial, progress, cancel)
            actual_size = partial.stat().st_size
            if actual_size != package.size:
                raise ToolsInstallError(
                    f"Download size {actual_size} does not match the manifest ({package.size})."
                )
            digest = hash_stream(partial, "sha1", cancel=cancel)
            if digest != package.sha1:
                raise ToolsInstallError(
                    "The download does not match Google's published SHA-1: not installed."
                )
        except ToolsInstallError:
            partial.unlink(missing_ok=True)
            raise
        except UpdateError as exc:
            partial.unlink(missing_ok=True)
            raise ToolsInstallError(str(exc)) from exc
        except OSError as exc:
            partial.unlink(missing_ok=True)
            raise ToolsInstallError(f"Could not download platform-tools: {exc}") from exc
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
        partial.replace(archive)

        staging = self.install_dir.with_name("platform-tools.staging")
        shutil.rmtree(staging, ignore_errors=True)
        try:
            # The archive contains a top-level ``platform-tools/`` folder.
            safe_extract(archive, staging)
            extracted = staging / "platform-tools"
            if not extracted.is_dir():
                raise ToolsInstallError("The archive did not contain a platform-tools folder.")
            shutil.rmtree(self.install_dir, ignore_errors=True)
            extracted.replace(self.install_dir)
        except ToolsInstallError:
            raise
        except UpdateError as exc:
            raise ToolsInstallError(str(exc)) from exc
        except OSError as exc:
            raise ToolsInstallError(f"Could not extract platform-tools: {exc}") from exc
        finally:
            shutil.rmtree(staging, ignore_errors=True)
            archive.unlink(missing_ok=True)
        log.info("Platform-tools installed", extra={"ctx": {"revision": package.revision}})
        return self.install_dir
