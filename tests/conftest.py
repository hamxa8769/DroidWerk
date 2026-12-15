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
