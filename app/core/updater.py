"""In-app updates from GitHub Releases.

Flow: **check** → **download** → **verify** → **install side-by-side** → **restart**.

* The latest release is read from ``https://api.github.com/repos/<owner>/<repo>/releases``.
* A release is installable only if it has a ``DroidWerk-<version>-win64.zip`` asset **and** a
  matching ``.sha256`` asset. The download is rejected if the checksum does not match.
* The new version is extracted next to the current one (``updates/DroidWerk-<version>/``),
  never over the running program. The user then restarts into it, and the old version stays
  available.
* Private repositories need a GitHub token. It is read from the ``DROIDWERK_GITHUB_TOKEN``
  (or ``GITHUB_TOKEN``) environment variable at request time and is **never stored or logged**.
* Requests identify only as ``DroidWerk-Updater/<version>``. No device or user data is sent.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

from app import __version__
from app.core.cancellation import CancelToken, ProgressCallback
from app.core.logging_config import get_logger
from app.firmware.checksum import CHUNK_SIZE, sha256_file

log = get_logger("updater")

DEFAULT_REPOSITORY = "hamxa8769/DroidWerk"
TOKEN_ENV_VARS = ("DROIDWERK_GITHUB_TOKEN", "GITHUB_TOKEN")
API_ROOT = "https://api.github.com"
_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$")
_ASSET = re.compile(r"^DroidWerk-(?P<version>[0-9A-Za-z.-]+)-win64\.zip$")
_SHA_LINE = re.compile(r"^\s*([0-9a-fA-F]{64})\b")


class UpdateError(RuntimeError):
    """Raised for network, verification or installation failures."""


def parse_version(text: str) -> tuple[int, int, int, tuple[int, str]]:
    """Sortable key for ``x.y.z[-pre]``; a pre-release sorts before its final release."""
    match = _VERSION.match(text.strip())
    if not match:
        raise ValueError(f"Not a semantic version: {text!r}")
    major, minor, patch, pre = match.groups()
    return int(major), int(minor), int(patch), (0, pre) if pre else (1, "")


def is_newer(candidate: str, current: str) -> bool:
    """True when ``candidate`` is a higher version than ``current``."""
    return parse_version(candidate) > parse_version(current)


def github_token() -> str | None:
    """Token from the environment, if set (never persisted)."""
    for name in TOKEN_ENV_VARS:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return None


class HttpClient(Protocol):
    """Minimal HTTP interface so tests never touch the network."""

    def get_json(self, url: str, headers: dict[str, str]) -> Any:
        """GET and decode JSON, or raise :class:`UpdateError`."""
        ...

    def get_text(self, url: str, headers: dict[str, str]) -> str:
        """GET a small text body."""
        ...

    def download(
        self,
        url: str,
        headers: dict[str, str],
        target: Path,
        progress: ProgressCallback | None,
        cancel: CancelToken | None,
    ) -> None:
        """Stream a file to ``target``."""
        ...


class UrllibClient:
    """Standard-library HTTP client with timeouts."""

    def __init__(self, timeout: float = 20.0) -> None:
        self._timeout = timeout

    def _open(self, url: str, headers: dict[str, str]) -> Any:
        if not url.startswith("https://"):
            raise UpdateError("Only HTTPS URLs are allowed")
        request = urllib.request.Request(url, headers=headers)
        try:
            return urllib.request.urlopen(request, timeout=self._timeout)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise UpdateError(
                    "Release information not found. If the repository is private, set "
                    "DROIDWERK_GITHUB_TOKEN; otherwise check the repository name."
                ) from exc
            if exc.code in (401, 403):
                raise UpdateError(
                    f"GitHub refused the request (HTTP {exc.code}): check the "
                    "token or try again later (rate limit)."
                ) from exc
            raise UpdateError(f"GitHub returned HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise UpdateError(f"Network error: {exc}") from exc

    def get_json(self, url: str, headers: dict[str, str]) -> Any:
        """GET JSON."""
        with self._open(url, headers) as response:
            try:
                return json.loads(self._read(response, 2_000_000).decode("utf-8"))
            except (ValueError, UnicodeDecodeError) as exc:
                raise UpdateError(f"Unexpected response: {exc}") from exc

    def get_text(self, url: str, headers: dict[str, str]) -> str:
        """GET small text."""
        with self._open(url, headers) as response:
            return self._read(response, 64_000).decode("utf-8", errors="replace")

    def download(
        self,
        url: str,
        headers: dict[str, str],
        target: Path,
        progress: ProgressCallback | None,
        cancel: CancelToken | None,
    ) -> None:
        """Stream to ``target`` with progress and cancellation."""
        with self._open(url, headers) as response, target.open("wb") as out:
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            while True:
                if cancel is not None:
                    cancel.raise_if_cancelled()
                chunk = self._read(response, CHUNK_SIZE)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if progress is not None:
                    progress(done, total)
            if total and done != total:
                raise UpdateError(f"Download incomplete ({done} of {total} bytes). Try again.")

    @staticmethod
    def _read(response: Any, size: int) -> bytes:
        """Read from a response, turning network failures into :class:`UpdateError`."""
        try:
            return bytes(response.read(size))
        except (TimeoutError, OSError, http.client.HTTPException) as exc:
            raise UpdateError(
                f"Download interrupted ({type(exc).__name__}). Check the connection and try again."
            ) from exc


@dataclass(frozen=True)
class ReleaseInfo:
    """An installable release."""

    version: str
    tag: str
    name: str
    notes: str
    published_at: str
    prerelease: bool
    html_url: str
    asset_name: str
    asset_api_url: str
    asset_size: int
    checksum_api_url: str | None


class CheckStatus(StrEnum):
    """Outcome of an update check."""

    UP_TO_DATE = "up_to_date"
    AVAILABLE = "available"
    ERROR = "error"


@dataclass(frozen=True)
class UpdateCheck:
    """Result of :meth:`Updater.check`."""

    status: CheckStatus
    message: str
    release: ReleaseInfo | None = None


def _pick_asset(
    assets: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    zip_asset = next((a for a in assets if _ASSET.match(str(a.get("name", "")))), None)
    if zip_asset is None:
        return None, None
    sha_name = f"{zip_asset['name']}.sha256"
    sha_asset = next((a for a in assets if a.get("name") == sha_name), None)
    return zip_asset, sha_asset


def release_from_json(data: dict[str, Any]) -> ReleaseInfo | None:
    """Convert one GitHub release object; ``None`` if it is a draft or has no package."""
    if data.get("draft"):
        return None
    tag = str(data.get("tag_name", ""))
    try:
        parse_version(tag)
    except ValueError:
        return None
    zip_asset, sha_asset = _pick_asset(list(data.get("assets") or []))
    if zip_asset is None:
        return None
    return ReleaseInfo(
        version=tag.lstrip("v"),
        tag=tag,
        name=str(data.get("name") or tag),
        notes=str(data.get("body") or ""),
        published_at=str(data.get("published_at") or ""),
        prerelease=bool(data.get("prerelease")),
        html_url=str(data.get("html_url") or ""),
        asset_name=str(zip_asset["name"]),
        asset_api_url=str(zip_asset["url"]),
        asset_size=int(zip_asset.get("size") or 0),
        checksum_api_url=str(sha_asset["url"]) if sha_asset else None,
    )


class Updater:
    """Check, download, verify and stage updates.

    Args:
        updates_dir: Where downloads and extracted versions go.
        repository: ``owner/name`` on GitHub.
        http: HTTP client (injected in tests).
        current_version: Version of the running app.
    """

    def __init__(
        self,
        updates_dir: Path,
        repository: str = DEFAULT_REPOSITORY,
        http: HttpClient | None = None,
        current_version: str = __version__,
        token_provider: Callable[[], str | None] = github_token,
    ) -> None:
        self.updates_dir = updates_dir
        self.repository = repository
        self._http = http or UrllibClient()
        self.current_version = current_version
        self._token = token_provider

    def _headers(self, accept: str = "application/vnd.github+json") -> dict[str, str]:
        headers = {
            "Accept": accept,
            "User-Agent": f"DroidWerk-Updater/{self.current_version}",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        token = self._token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def check(self, include_prereleases: bool = False) -> UpdateCheck:
        """Find the newest installable release. Never raises."""
        if not _REPO.match(self.repository):
            return UpdateCheck(CheckStatus.ERROR, f"Invalid repository name: {self.repository!r}")
        url = f"{API_ROOT}/repos/{self.repository}/releases?per_page=20"
        try:
            data = self._http.get_json(url, self._headers())
        except UpdateError as exc:
            log.warning("Update check failed", extra={"ctx": {"error": str(exc)}})
            return UpdateCheck(CheckStatus.ERROR, str(exc))
        if not isinstance(data, list):
            return UpdateCheck(CheckStatus.ERROR, "Unexpected response from GitHub")
        releases = [r for r in (release_from_json(d) for d in data if isinstance(d, dict)) if r]
        if not include_prereleases:
            releases = [r for r in releases if not r.prerelease]
        if not releases:
            return UpdateCheck(
                CheckStatus.UP_TO_DATE,
                "No installable release found"
                + (
                    ""
                    if include_prereleases
                    else " (pre-releases are hidden; enable them in Settings)"
                )
                + ".",
            )
        newest = max(releases, key=lambda r: parse_version(r.version))
        if is_newer(newest.version, self.current_version):
            log.info("Update available", extra={"ctx": {"version": newest.version}})
            return UpdateCheck(
                CheckStatus.AVAILABLE, f"Version {newest.version} is available.", newest
            )
        return UpdateCheck(
            CheckStatus.UP_TO_DATE,
            f"You are running the latest version ({self.current_version}).",
            newest,
        )

    def download_and_verify(
        self,
        release: ReleaseInfo,
        progress: ProgressCallback | None = None,
        cancel: CancelToken | None = None,
    ) -> Path:
        """Download the package, verify its SHA-256 and extract it. Returns the new exe path.

        Raises:
            UpdateError: missing checksum, mismatch, unsafe archive or I/O failure.
        """
        if release.checksum_api_url is None:
            raise UpdateError("The release has no .sha256 checksum: refusing to install it.")
        self.updates_dir.mkdir(parents=True, exist_ok=True)
        expected_text = self._http.get_text(
            release.checksum_api_url, self._headers("application/octet-stream")
        )
        match = _SHA_LINE.match(expected_text)
        if not match:
            raise UpdateError("The checksum file is malformed.")
        expected = match.group(1).lower()

        archive = self.updates_dir / release.asset_name
        partial = archive.with_name(archive.name + ".part")
        try:
            self._http.download(
                release.asset_api_url,
                self._headers("application/octet-stream"),
                partial,
                progress,
                cancel,
            )
            digest = sha256_file(partial, cancel=cancel)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
        if digest != expected:
            partial.unlink(missing_ok=True)
            raise UpdateError("Downloaded package does not match its SHA-256: not installed.")
        partial.replace(archive)

        target = self.updates_dir / f"DroidWerk-{release.version}"
        staging = target.with_name(target.name + ".staging")
        shutil.rmtree(staging, ignore_errors=True)
        try:
            safe_extract(archive, staging)
            root = staging / "DroidWerk"
            exe = root / "DroidWerk.exe"
            if not exe.is_file():
                raise UpdateError("The package does not contain DroidWerk/DroidWerk.exe.")
            shutil.rmtree(target, ignore_errors=True)
            root.replace(target)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        archive.unlink(missing_ok=True)
        log.info("Update staged", extra={"ctx": {"version": release.version}})
        return target / "DroidWerk.exe"

    @staticmethod
    def launch(exe: Path) -> None:
        """Start the new version (the caller then quits the running app)."""
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
        subprocess.Popen([str(exe)], cwd=str(exe.parent), creationflags=flags, close_fds=True)


def safe_extract(archive: Path, destination: Path, max_bytes: int = 2 * 1024**3) -> None:
    """Extract a zip, refusing absolute paths, ``..`` traversal and oversized content."""
    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    with zipfile.ZipFile(archive) as zf:
        total = sum(i.file_size for i in zf.infolist())
        if total > max_bytes:
            raise UpdateError("Package is unexpectedly large.")
        for info in zf.infolist():
            path = (destination / info.filename).resolve()
            if root != path and root not in path.parents:
                raise UpdateError(f"Unsafe path in package: {info.filename}")
        zf.extractall(destination)


def running_frozen() -> bool:
    """True when running the packaged executable (updates can be installed)."""
    return bool(getattr(sys, "frozen", False))
