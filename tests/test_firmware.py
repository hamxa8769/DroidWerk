"""Firmware management tests. **Planned: Phase 3.**

Kept as visible skips so the test report shows what is not built yet.
"""

import pytest

pytestmark = pytest.mark.skip(reason="Firmware manager planned for Phase 3")


def test_sha256_verification() -> None:
    """Phase 3: checksum of an imported package matches the published value."""


def test_incompatible_model_is_rejected() -> None:
    """Phase 3: a package for another model is refused."""


def test_invalid_package_is_rejected() -> None:
    """Phase 3: a corrupt or unknown archive is refused."""
