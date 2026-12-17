"""Request-scoped context: correlation id and the authenticated principal."""
from __future__ import annotations

import uuid
from contextvars import ContextVar
from typing import Any

correlation_id_var: ContextVar[str | None] = ContextVar("correlation_id", default=None)
principal_var: ContextVar[Any] = ContextVar("principal", default=None)
bearer_token_var: ContextVar[str | None] = ContextVar("bearer_token", default=None)


def new_correlation_id() -> str:
    return f"c-{uuid.uuid4().hex[:16]}"


def get_correlation_id() -> str:
    cid = correlation_id_var.get()
    if cid is None:
        cid = new_correlation_id()
        correlation_id_var.set(cid)
    return cid
