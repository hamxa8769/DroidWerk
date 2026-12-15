"""Structured logging and personal-data redaction."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from app.core.logging_config import (
    LOG_FILE_NAME,
    ROOT_LOGGER,
    SensitiveValueRegistry,
    configure_logging,
    get_logger,
    mask_identifier,
)


def test_mask_is_stable_and_hides_value() -> None:
    token = mask_identifier("R58M123ABCD")
    assert token == mask_identifier("R58M123ABCD")
    assert "R58M" not in token and token.startswith("<serial:")


def test_registry_redacts_registered_values(registry: SensitiveValueRegistry) -> None:
    registry.register("R58M123ABCD")
    registry.register("ab")  # too short: ignored
    registry.register(None)
    assert len(registry) == 1
    assert "R58M123ABCD" not in registry.redact("serial=R58M123ABCD ok")


def test_registry_redacts_imei_shaped_numbers(registry: SensitiveValueRegistry) -> None:
    text = registry.redact("imei 356938035643809 build 12345")
    assert "356938035643809" not in text
    assert "<imei:" in text and "12345" in text


def test_log_file_is_json_and_redacted(tmp_path: Path) -> None:
    registry = SensitiveValueRegistry()
    registry.register("SERIAL0001XYZ")
    configure_logging(tmp_path, level="DEBUG", registry=registry, console=False)
    get_logger("test").info(
        "device SERIAL0001XYZ attached", extra={"ctx": {"serial": "SERIAL0001XYZ", "n": 1}}
    )
    for handler in logging.getLogger(ROOT_LOGGER).handlers:
        handler.flush()
    lines = (tmp_path / LOG_FILE_NAME).read_text(encoding="utf-8").strip().splitlines()
    record = json.loads(lines[-1])
    assert record["level"] == "INFO"
    assert record["logger"] == "droidwerk.test"
    assert "SERIAL0001XYZ" not in lines[-1]
    assert record["ctx"]["n"] == 1


def test_reconfigure_replaces_handlers(tmp_path: Path) -> None:
    configure_logging(tmp_path, console=True)
    configure_logging(tmp_path, console=False)
    assert len(logging.getLogger(ROOT_LOGGER).handlers) == 1
