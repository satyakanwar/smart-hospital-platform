"""Structured JSON logging (case study section 7.4) with PII scrubbing."""
from __future__ import annotations

import logging
import sys
from datetime import datetime, timezone

from opentelemetry import trace
from pythonjsonlogger.json import JsonFormatter

from .context import correlation_id_var, principal_var

# Keys that must never reach logs. Values are replaced, not just hidden.
_BLOCKED_KEYS = {
    "name", "first_name", "last_name", "full_name", "phone", "email", "address",
    "date_of_birth", "dob", "insurance_number", "note", "notes", "text", "prompt",
    "completion", "password", "token", "authorization", "value", "result_value",
}

_SERVICE_NAME = "service"
_STANDARD = set(vars(logging.LogRecord("x", 0, "x", 0, "x", None, None))) | {"message", "asctime"}


class _ContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.service = _SERVICE_NAME
        record.correlation_id = correlation_id_var.get()
        span = trace.get_current_span()
        ctx = span.get_span_context() if span else None
        record.trace_id = format(ctx.trace_id, "032x") if ctx and ctx.is_valid else None
        record.span_id = format(ctx.span_id, "016x") if ctx and ctx.is_valid else None
        principal = principal_var.get()
        if principal is not None and not hasattr(record, "user_role"):
            record.user_role = getattr(principal, "role", None)
        for key in list(record.__dict__.keys()):
            if key not in _STANDARD and key.lower() in _BLOCKED_KEYS:
                setattr(record, key, "[redacted]")
        return True


class _Formatter(JsonFormatter):
    def add_fields(self, log_record, record, message_dict):  # type: ignore[override]
        super().add_fields(log_record, record, message_dict)
        log_record["ts"] = datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat()
        log_record["level"] = record.levelname
        log_record.setdefault("event", record.getMessage())
        log_record.pop("message", None)
        log_record.pop("color_message", None)
        for k in ("taskName",):
            log_record.pop(k, None)


def setup_logging(service_name: str, level: str = "INFO") -> None:
    global _SERVICE_NAME
    _SERVICE_NAME = service_name
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_Formatter("%(service)s %(correlation_id)s %(trace_id)s %(message)s"))
    handler.addFilter(_ContextFilter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())
    for noisy in ("uvicorn.access", "httpx", "httpcore", "azure", "sqlalchemy.engine"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
