"""Streaming integrity checks for firmware packages.

* SHA-256 of any file, with progress reporting and cancellation (packages can be several GB).
* Sidecar reference files (``<package>.sha256`` / ``.sha256sum``) in the standard
  ``<hex>  <filename>`` format.
* Samsung Odin ``.tar.md5`` packages, which carry an MD5 of the tar data appended as a final
  ``<md5>  <name>`` line. This proves the download is intact, not that it is authentic.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from app.core.cancellation import CancelToken, ProgressCallback

CHUNK_SIZE = 1024 * 1024
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_SIDECAR_LINE = re.compile(r"^\s*([0-9a-fA-F]{64})\b")
_TAR_MD5_TRAILER = re.compile(rb"([0-9a-f]{32})[ \t]+[^\r\n]+\r?\n?$")


def normalize_sha256(value: str) -> str:
    """Return a lowercase 64-hex digest, or raise ``ValueError`` for anything else."""
    digest = value.strip().lower()
    if digest.startswith("sha256:"):
        digest = digest[7:]
    if not _SHA256.match(digest):
        raise ValueError("A SHA-256 checksum must be exactly 64 hexadecimal characters")
    return digest


def hash_stream(
    path: Path,
    algorithm: str = "sha256",
    limit: int | None = None,
    progress: ProgressCallback | None = None,
    cancel: CancelToken | None = None,
) -> str:
    """Hash ``path`` (optionally only its first ``limit`` bytes) and return the hex digest.

    Raises:
        app.core.cancellation.OperationCancelledError: if ``cancel`` is triggered.
        OSError: if the file cannot be read.
    """
    total = path.stat().st_size if limit is None else limit
    hasher = hashlib.new(algorithm)
    done = 0
    with path.open("rb") as handle:
        while done < total:
            if cancel is not None:
                cancel.raise_if_cancelled()
            chunk = handle.read(min(CHUNK_SIZE, total - done))
            if not chunk:
                break
            hasher.update(chunk)
            done += len(chunk)
            if progress is not None:
                progress(done, total)
    return hasher.hexdigest()


def sha256_file(
    path: Path, progress: ProgressCallback | None = None, cancel: CancelToken | None = None
) -> str:
    """SHA-256 of a whole file."""
    return hash_stream(path, "sha256", progress=progress, cancel=cancel)


def find_reference_sha256(package: Path) -> str | None:
    """Read a published checksum from a sidecar file next to ``package``, if one exists."""
    for suffix in (".sha256", ".sha256sum", ".sha256.txt"):
        sidecar = package.with_name(package.name + suffix)
        if sidecar.is_file() and sidecar.stat().st_size < 4096:
            match = _SIDECAR_LINE.match(sidecar.read_text(encoding="utf-8", errors="replace"))
            if match:
                return match.group(1).lower()
    return None


def read_tar_md5_trailer(path: Path) -> tuple[str, int] | None:
    """Return ``(md5_hex, tar_length)`` for a Samsung ``.tar.md5`` file, or ``None``."""
    size = path.stat().st_size
    tail_len = min(512, size)
    with path.open("rb") as handle:
        handle.seek(size - tail_len)
        tail = handle.read(tail_len)
    match = _TAR_MD5_TRAILER.search(tail)
    if not match:
        return None
    trailer_start = size - tail_len + match.start()
    return match.group(1).decode("ascii"), trailer_start


def verify_tar_md5(
    path: Path, progress: ProgressCallback | None = None, cancel: CancelToken | None = None
) -> bool | None:
    """Check a ``.tar.md5`` file's embedded MD5.

    Returns ``True``/``False`` for match/mismatch, or ``None`` if the file has no trailer.
    """
    trailer = read_tar_md5_trailer(path)
    if trailer is None:
        return None
    expected, tar_length = trailer
    actual = hash_stream(path, "md5", limit=tar_length, progress=progress, cancel=cancel)
    return actual == expected
