"""In-app updater: version logic, release parsing, verification and safe installation."""

from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path
from typing import Any

import pytest

from app.core.cancellation import CancelToken
from app.core.updater import (
    CheckStatus,
    ReleaseInfo,
    UpdateError,
    Updater,
    is_newer,
    parse_version,
    release_from_json,
    safe_extract,
)


def make_package(version: str = "0.9.0") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("DroidWerk/DroidWerk.exe", b"MZ fake exe")
        zf.writestr("DroidWerk/_internal/readme.txt", f"version {version}")
    return buf.getvalue()


def release_json(
    tag: str = "v0.9.0", prerelease: bool = False, draft: bool = False, with_sha: bool = True
) -> dict[str, Any]:
    name = f"DroidWerk-{tag.lstrip('v')}-win64.zip"
    assets = [{"name": name, "url": f"https://api.github.com/assets/{tag}", "size": 1234}]
    if with_sha:
        assets.append({"name": name + ".sha256", "url": f"https://api.github.com/sha/{tag}"})
    return {
        "tag_name": tag,
        "name": f"DroidWerk {tag}",
        "body": "Notes",
        "draft": draft,
        "prerelease": prerelease,
        "html_url": f"https://github.com/x/y/releases/{tag}",
        "published_at": "2026-12-16T00:00:00Z",
        "assets": assets,
    }


class FakeHttp:
    def __init__(
        self,
        releases: Any = None,
        package: bytes = b"",
        checksum: str | None = None,
        error: Exception | None = None,
    ) -> None:
        self.releases, self.package, self.error = releases or [], package, error
        self.checksum = checksum if checksum is not None else hashlib.sha256(package).hexdigest()
        self.headers: list[dict[str, str]] = []

    def get_json(self, url: str, headers: dict[str, str]) -> Any:
        self.headers.append(headers)
        if self.error:
            raise self.error
        assert url.startswith("https://api.github.com/repos/owner/repo/releases")
        return self.releases

    def get_text(self, url: str, headers: dict[str, str]) -> str:
        return f"{self.checksum}  package.zip\n"

    def download(self, url, headers, target, progress, cancel):  # type: ignore[no-untyped-def]
        if cancel is not None:
            cancel.raise_if_cancelled()
        target.write_bytes(self.package)
        if progress:
            progress(len(self.package), len(self.package))


def updater(
    tmp_path: Path, http: FakeHttp, current: str = "0.7.0", token: str | None = None
) -> Updater:
    return Updater(tmp_path / "updates", "owner/repo", http, current, lambda: token)


# ---------------------------------------------------------------- versions
@pytest.mark.parametrize(
    ("candidate", "current", "newer"),
    [
        ("0.8.0", "0.7.0", True),
        ("v1.0.0", "0.9.9", True),
        ("0.7.0", "0.7.0", False),
        ("0.7.0-rc.1", "0.7.0", False),
        ("0.7.0", "0.7.0-rc.1", True),
        ("0.6.9", "0.7.0", False),
    ],
)
def test_is_newer(candidate: str, current: str, newer: bool) -> None:
    assert is_newer(candidate, current) is newer


def test_bad_version_rejected() -> None:
    with pytest.raises(ValueError):
        parse_version("latest")


# ---------------------------------------------------------------- release parsing
def test_release_parsing_rules() -> None:
    assert release_from_json(release_json(draft=True)) is None
    assert release_from_json({"tag_name": "nightly", "assets": []}) is None
    assert (
        release_from_json({**release_json(), "assets": [{"name": "other.zip", "url": "u"}]}) is None
    )
    info = release_from_json(release_json(with_sha=False))
    assert info is not None and info.checksum_api_url is None and info.version == "0.9.0"


# ---------------------------------------------------------------- check
def test_check_finds_newest_stable(tmp_path: Path) -> None:
    http = FakeHttp(
        [
            release_json("v0.8.0"),
            release_json("v0.9.0"),
            release_json("v1.0.0-beta.1", prerelease=True),
        ]
    )
    result = updater(tmp_path, http).check()
    assert result.status is CheckStatus.AVAILABLE and result.release is not None
    assert result.release.version == "0.9.0"
    pre = updater(tmp_path, http).check(include_prereleases=True)
    assert pre.release is not None and pre.release.version == "1.0.0-beta.1"


def test_check_up_to_date_and_hidden_prereleases(tmp_path: Path) -> None:
    assert (
        updater(tmp_path, FakeHttp([release_json("v0.7.0")])).check().status
        is CheckStatus.UP_TO_DATE
    )
    only_pre = updater(tmp_path, FakeHttp([release_json("v0.8.0", prerelease=True)])).check()
    assert (
        only_pre.status is CheckStatus.UP_TO_DATE and "pre-releases are hidden" in only_pre.message
    )


def test_check_errors_never_raise(tmp_path: Path) -> None:
    result = updater(tmp_path, FakeHttp(error=UpdateError("Network error: offline"))).check()
    assert result.status is CheckStatus.ERROR and "offline" in result.message
    bad = Updater(tmp_path, "not a repo", FakeHttp()).check()
    assert bad.status is CheckStatus.ERROR
    weird = updater(tmp_path, FakeHttp(releases={"message": "x"})).check()
    assert weird.status is CheckStatus.ERROR


def test_token_only_sent_when_present(tmp_path: Path) -> None:
    http = FakeHttp([])
    updater(tmp_path, http).check()
    updater(tmp_path, http, token="secret-token").check()
    assert "Authorization" not in http.headers[0]
    assert http.headers[1]["Authorization"] == "Bearer secret-token"
    assert http.headers[1]["User-Agent"].startswith("DroidWerk-Updater/")


# ---------------------------------------------------------------- download & install
def _release(tmp_path: Path, http: FakeHttp) -> ReleaseInfo:
    result = updater(tmp_path, http).check()
    assert result.release is not None
    return result.release


def test_download_verify_and_stage(tmp_path: Path) -> None:
    http = FakeHttp([release_json()], package=make_package())
    exe = updater(tmp_path, http).download_and_verify(_release(tmp_path, http))
    assert exe == tmp_path / "updates" / "DroidWerk-0.9.0" / "DroidWerk.exe"
    assert exe.read_bytes() == b"MZ fake exe"
    assert not list((tmp_path / "updates").glob("*.zip*"))


def test_checksum_mismatch_rejected(tmp_path: Path) -> None:
    http = FakeHttp([release_json()], package=make_package(), checksum="0" * 64)
    with pytest.raises(UpdateError, match="does not match"):
        updater(tmp_path, http).download_and_verify(_release(tmp_path, http))
    assert not (tmp_path / "updates" / "DroidWerk-0.9.0").exists()


def test_missing_or_malformed_checksum_rejected(tmp_path: Path) -> None:
    http = FakeHttp([release_json(with_sha=False)], package=make_package())
    with pytest.raises(UpdateError, match=r"no \.sha256"):
        updater(tmp_path, http).download_and_verify(_release(tmp_path, http))
    http = FakeHttp([release_json()], package=make_package(), checksum="nope")
    with pytest.raises(UpdateError, match="malformed"):
        updater(tmp_path, http).download_and_verify(_release(tmp_path, http))


def test_package_without_exe_rejected(tmp_path: Path) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("Other/thing.txt", "x")
    http = FakeHttp([release_json()], package=buf.getvalue())
    with pytest.raises(UpdateError, match="does not contain"):
        updater(tmp_path, http).download_and_verify(_release(tmp_path, http))


def test_cancelled_download_cleans_up(tmp_path: Path) -> None:
    from app.core.cancellation import OperationCancelledError

    http = FakeHttp([release_json()], package=make_package())
    token = CancelToken()
    token.cancel()
    with pytest.raises(OperationCancelledError):
        updater(tmp_path, http).download_and_verify(_release(tmp_path, http), cancel=token)
    assert not list((tmp_path / "updates").glob("*.part"))


def test_safe_extract_blocks_traversal(tmp_path: Path) -> None:
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("../outside.txt", "x")
    with pytest.raises(UpdateError, match="Unsafe path"):
        safe_extract(evil, tmp_path / "out")
    assert not (tmp_path / "outside.txt").exists()


# ---------------------------------------------------------------- real client error handling
class _Response:
    def __init__(self, chunks: list[bytes | Exception], length: int) -> None:
        self._chunks, self.headers = chunks, {"Content-Length": str(length)}

    def read(self, size: int) -> bytes:
        item = self._chunks.pop(0) if self._chunks else b""
        if isinstance(item, Exception):
            raise item
        return item

    def __enter__(self):  # type: ignore[no-untyped-def]
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def test_urllib_client_wraps_timeouts_and_short_downloads(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from app.core.updater import UrllibClient

    client = UrllibClient()
    monkeypatch.setattr(
        client, "_open", lambda url, headers: _Response([b"abc", TimeoutError("slow")], 10)
    )
    with pytest.raises(UpdateError, match="interrupted"):
        client.download("https://x", {}, tmp_path / "a", None, None)
    monkeypatch.setattr(client, "_open", lambda url, headers: _Response([b"abc"], 10))
    with pytest.raises(UpdateError, match="incomplete"):
        client.download("https://x", {}, tmp_path / "b", None, None)
    monkeypatch.setattr(client, "_open", lambda url, headers: _Response([OSError("reset")], 0))
    with pytest.raises(UpdateError, match="interrupted"):
        client.get_text("https://x", {})
    with pytest.raises(UpdateError, match="HTTPS"):
        UrllibClient()._open("http://insecure", {})


def test_interrupted_download_leaves_no_partial(tmp_path: Path) -> None:
    class Flaky(FakeHttp):
        def download(self, url, headers, target, progress, cancel):  # type: ignore[no-untyped-def]
            target.write_bytes(b"half")
            raise UpdateError("Download interrupted (TimeoutError).")

    http = Flaky([release_json()], package=make_package())
    with pytest.raises(UpdateError, match="interrupted"):
        updater(tmp_path, http).download_and_verify(_release(tmp_path, http))
    assert not list((tmp_path / "updates").glob("*.part"))
