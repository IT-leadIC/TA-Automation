"""Structured JSON logging with correlation IDs and PII/secret redaction."""

from __future__ import annotations

import json
import logging
import re
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

correlation_id_var: ContextVar[str | None] = ContextVar("correlation_id", default=None)

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# Indian and international phone numbers: optional +CC, 10+ digits with separators.
_PHONE = re.compile(r"(?<!\w)(?:\+?\d{1,3}[\s-]?)?(?:\d[\s-]?){9}\d(?!\w)")
_SECRET_KV = re.compile(
    # An optional auth scheme ("Bearer", "Basic") is consumed too, so the credential after it
    # is redacted rather than the scheme word.
    r"(?i)\b(password|passwd|secret|token|api[_-]?key|authorization|cookie)\b(\s*[:=]\s*)"
    r"(?:(?:bearer|basic|token)\s+)?(\S+)"
)


def redact(text: str) -> str:
    """Remove emails, phone numbers and key=value secrets from a log message."""
    text = _SECRET_KV.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", text)
    text = _EMAIL.sub("[EMAIL]", text)
    return _PHONE.sub("[PHONE]", text)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": redact(record.getMessage()),
            "correlation_id": correlation_id_var.get(),
        }
        if record.exc_info:
            entry["exc"] = redact(self.formatException(record.exc_info))
        return json.dumps(entry, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    # uvicorn's access log prints full URLs (may contain reset tokens); our middleware logs instead.
    logging.getLogger("uvicorn.access").disabled = True
