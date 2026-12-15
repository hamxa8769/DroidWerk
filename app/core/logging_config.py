"""Structured logging with personal-data redaction.

* A rotating JSON-lines file (``logs/droidwerk.jsonl``) gives machine-readable records.
* The console gets a short human-readable format.
* :class:`RedactionFilter` runs before every handler, so device serial numbers and
  IMEI-shaped numbers never reach a log file, the console or the UI log view.

Use :func:`get_logger` everywhere and pass structured context with ``extra={"ctx": {...}}``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

ROOT_LOGGER = "droidwerk"
LOG_FILE_NAME = "droidwerk.jsonl"

# 15-digit numbers (IMEI) and 14-digit + check (MEID-like) sequences that are not part of a
# longer digit run. Redacting all of them is deliberately conservative.
_IMEI_PATTERN = re.compile(r"(?<!\d)\d{14,16}(?!\d)")


def mask_identifier(value: str, kind: str = "serial") -> str:
    """Return a stable, non-reversible token for a sensitive identifier.

    The same input always maps to the same token, so log lines stay correlatable without
    revealing the identifier itself.

    >>> mask_identifier("R58M123ABC")[:8]
    '<serial:'
    """
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:8]
    return f"<{kind}:{digest}>"


class SensitiveValueRegistry:
    """Thread-safe set of strings (such as serial numbers) that must never be logged."""

    MIN_LENGTH = 4

    def __init__(self) -> None:
        self._values: dict[str, str] = {}
        self._lock = threading.Lock()

    def register(self, value: str | None, kind: str = "serial") -> None:
        """Mark ``value`` as sensitive. Short or empty values are ignored."""
        if not value or len(value) < self.MIN_LENGTH:
            return
        with self._lock:
            self._values.setdefault(value, mask_identifier(value, kind))

    def redact(self, text: str) -> str:
        """Replace every registered value and IMEI-shaped number inside ``text``."""
        with self._lock:
            items = sorted(self._values.items(), key=lambda kv: len(kv[0]), reverse=True)
        for raw, token in items:
            if raw in text:
                text = text.replace(raw, token)
        return _IMEI_PATTERN.sub(lambda m: mask_identifier(m.group(0), "imei"), text)

    def __len__(self) -> int:
        with self._lock:
            return len(self._values)


#: Process-wide registry used by the default logging setup.
SENSITIVE_VALUES = SensitiveValueRegistry()


class RedactionFilter(logging.Filter):
    """Rewrite the message and structured context of each record with redacted values."""

    def __init__(self, registry: SensitiveValueRegistry) -> None:
        super().__init__()
        self._registry = registry

    def filter(self, record: logging.LogRecord) -> bool:
        """Redact in place and always keep the record."""
        message = record.getMessage()
        record.msg = self._registry.redact(message)
        record.args = None
        ctx = getattr(record, "ctx", None)
        if isinstance(ctx, dict):
            record.ctx = {k: self._redact_value(v) for k, v in ctx.items()}
        return True

    def _redact_value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self._registry.redact(value)
        if isinstance(value, dict):
            return {k: self._redact_value(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self._redact_value(v) for v in value]
        return value


class JsonFormatter(logging.Formatter):
    """Format records as one JSON object per line."""

    def format(self, record: logging.LogRecord) -> str:
        """Serialize ``record`` with timestamp, level, logger, message and context."""
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        ctx = getattr(record, "ctx", None)
        if ctx:
            payload["ctx"] = ctx
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


class HumanFormatter(logging.Formatter):
    """Compact single-line format for the console and the UI log view."""

    def __init__(self) -> None:
        super().__init__("%(asctime)s  %(levelname)-7s  %(name)s: %(message)s", "%H:%M:%S")

    def format(self, record: logging.LogRecord) -> str:
        """Append structured context as ``key=value`` pairs."""
        text = super().format(record)
        ctx = getattr(record, "ctx", None)
        if ctx:
            text += "  " + " ".join(f"{k}={v}" for k, v in ctx.items())
        return text


def configure_logging(
    logs_dir: Path,
    level: str = "INFO",
    registry: SensitiveValueRegistry | None = None,
    console: bool = True,
) -> logging.Logger:
    """Configure the ``droidwerk`` logger tree and return its root.

    Calling this again replaces the previously installed handlers, so it is safe to call
    after the user changes the log level.
    """
    registry = registry if registry is not None else SENSITIVE_VALUES
    logs_dir.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger(ROOT_LOGGER)
    root.setLevel(level)
    root.propagate = False
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    for existing in list(root.filters):
        root.removeFilter(existing)

    redaction = RedactionFilter(registry)

    file_handler = RotatingFileHandler(
        logs_dir / LOG_FILE_NAME, maxBytes=2_000_000, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(JsonFormatter())
    file_handler.addFilter(redaction)
    root.addHandler(file_handler)

    if console:
        stream = logging.StreamHandler()
        stream.setFormatter(HumanFormatter())
        stream.addFilter(redaction)
        root.addHandler(stream)

    return root


def attach_handler(
    handler: logging.Handler, registry: SensitiveValueRegistry | None = None
) -> None:
    """Attach an extra handler (for example the UI log view) with redaction applied."""
    handler.addFilter(RedactionFilter(registry if registry is not None else SENSITIVE_VALUES))
    if handler.formatter is None:
        handler.setFormatter(HumanFormatter())
    logging.getLogger(ROOT_LOGGER).addHandler(handler)


def get_logger(name: str) -> logging.Logger:
    """Return a child of the ``droidwerk`` logger, e.g. ``get_logger("usb")``."""
    return logging.getLogger(f"{ROOT_LOGGER}.{name}")
