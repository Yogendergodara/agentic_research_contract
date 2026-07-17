"""Structured JSON logging configuration."""

from __future__ import annotations

import logging
import sys
from typing import Any

try:
    from pythonjsonlogger.json import JsonFormatter as _JsonFormatter
except ImportError:  # pragma: no cover - backward compatibility
    from pythonjsonlogger.jsonlogger import JsonFormatter as _JsonFormatter

_configured = False


class ReasoningJsonFormatter(_JsonFormatter):
    """Ensure standard fields are always present on log records."""

    def add_fields(
        self,
        log_record: dict[str, Any],
        record: logging.LogRecord,
        message_dict: dict[str, Any],
    ) -> None:
        super().add_fields(log_record, record, message_dict)
        log_record.setdefault("timestamp", self.formatTime(record, self.datefmt))
        log_record.setdefault("level", record.levelname)
        log_record.setdefault("message", record.getMessage())


def configure_logging(log_level: str = "INFO") -> None:
    """Configure JSON logging once at application startup."""
    global _configured
    if _configured:
        return

    level = getattr(logging, log_level.upper(), logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    formatter = ReasoningJsonFormatter(
        "%(timestamp)s %(level)s %(name)s %(message)s %(request_id)s %(tool_name)s"
    )
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)

    _configured = True


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def safe_preview(text: str | None, max_len: int = 200) -> str:
    """Return a truncated preview safe for logs."""
    if not text:
        return ""
    if len(text) <= max_len:
        return text
    return f"{text[:max_len]}... [truncated, {len(text)} chars total]"
