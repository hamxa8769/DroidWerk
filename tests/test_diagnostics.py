"""Diagnostics tests. **Planned: Phase 4.**

Kept as visible skips so the test report shows what is not built yet.
"""

import pytest

pytestmark = pytest.mark.skip(reason="Diagnostics planned for Phase 4")


def test_bootloop_diagnosis() -> None:
    """Phase 4: bootloop symptoms produce a software-fault report."""


def test_report_generation() -> None:
    """Phase 4: a diagnostic report file is written and recorded."""


def test_recovery_cancellation() -> None:
    """Phase 4: cancelling a recovery workflow leaves the device untouched."""
