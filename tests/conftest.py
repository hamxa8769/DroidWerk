"""Shared fixtures. All tests run without hardware, network or a visible window."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault(
        "QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts")
    )

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.communication.usb_manager import UsbDevice, UsbInterface  # noqa: E402
from app.core.logging_config import SensitiveValueRegistry  # noqa: E402
from app.database.database import Database  # noqa: E402


@pytest.fixture(scope="session")
def qapp() -> object:
    """A single offscreen QApplication for tests that construct Qt objects."""
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def db() -> Iterator[Database]:
    """Fresh, migrated in-memory database."""
    database = Database(":memory:")
    database.open()
    yield database
    database.close()


@pytest.fixture
def registry() -> SensitiveValueRegistry:
    """Isolated sensitive-value registry."""
    return SensitiveValueRegistry()


def make_device(
    vid: str = "04E8",
    pid: str = "6860",
    instance: str = "R58M00TESTSERIAL",
    name: str = "SAMSUNG Mobile USB Composite Device",
    problem_code: int = 0,
    interfaces: tuple[UsbInterface, ...] = (),
) -> UsbDevice:
    """Build a simulated USB device."""
    return UsbDevice(
        instance_id=f"USB\\VID_{vid}&PID_{pid}\\{instance}",
        vendor_id=vid,
        product_id=pid,
        name=name,
        problem_code=problem_code,
        interfaces=interfaces,
        serial=instance if "&" not in instance else None,
    )


@pytest.fixture
def device_factory():  # type: ignore[no-untyped-def]
    """Expose :func:`make_device` to tests."""
    return make_device


class FakeRunner:
    """Scripted adb/fastboot runner keyed by ``(tool, *args)`` without the executable path.

    A value may be a ``(returncode, stdout, stderr)`` tuple or an exception to raise.
    Every call is recorded in ``calls``.
    """

    def __init__(self, responses: dict[tuple[str, ...], object]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, args, timeout):  # type: ignore[no-untyped-def]
        import subprocess as sp

        key = (Path(args[0]).stem, *args[1:])
        self.calls.append(key)
        response = self.responses.get(key, (1, "", "unexpected command"))
        if isinstance(response, BaseException):
            raise response
        code, out, err = response  # type: ignore[misc]
        return sp.CompletedProcess(list(args), code, out, err)


@pytest.fixture
def fake_runner():  # type: ignore[no-untyped-def]
    """Factory for :class:`FakeRunner`."""
    return FakeRunner


@pytest.fixture
def no_tools_locator(tmp_path):  # type: ignore[no-untyped-def]
    """Locator that finds nothing (keeps tests hermetic even on machines with an SDK)."""
    from app.communication.platform_tools import PlatformToolsLocator

    return PlatformToolsLocator(tmp_path, env={}, which=lambda _n: None)
