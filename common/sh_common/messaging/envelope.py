"""Common event envelope (case study section 4.3) and topology lookup."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

import yaml
from opentelemetry import trace
from pydantic import BaseModel, ConfigDict, Field

from ..config import get_settings
from ..context import get_correlation_id
from ..privacy import patient_ref


class EventEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=8, max_length=64)
    event_type: str = Field(pattern=r"^[A-Z][A-Za-z]+$")
    event_version: int = Field(default=1, ge=1)
    occurred_at: datetime
    producer: str
    correlation_id: str
    traceparent: str | None = None
    patient_ref: str | None = None
    data: dict[str, Any]


def current_traceparent() -> str | None:
    ctx = trace.get_current_span().get_span_context()
    if not ctx.is_valid:
        return None
    return f"00-{ctx.trace_id:032x}-{ctx.span_id:016x}-{int(ctx.trace_flags):02x}"


def build_event(event_type: str, data: dict[str, Any], *, patient_id: str | None = None,
                version: int = 1, producer: str | None = None) -> EventEnvelope:
    """Events carry identifiers and the pseudonymous patient_ref, never names or clinical text."""
    return EventEnvelope(
        event_id=str(uuid.uuid4()),
        event_type=event_type,
        event_version=version,
        occurred_at=datetime.now(timezone.utc),
        producer=producer or get_settings().service_name,
        correlation_id=get_correlation_id(),
        traceparent=current_traceparent(),
        patient_ref=patient_ref(patient_id),
        data=data,
    )


@lru_cache
def load_topology(path: str | None = None) -> dict:
    with open(path or get_settings().topology_file, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def topic_for(event_type: str) -> str:
    topo = load_topology()
    for topic, spec in topo["topics"].items():
        if event_type in spec["events"]:
            return topic
    raise KeyError(f"Event type {event_type} is not in the topology")


def subscriptions_for(subscriber: str) -> dict[str, list[str]]:
    """topic -> event types the subscriber receives."""
    return load_topology()["subscriptions"].get(subscriber, {})


def subscribers_of(topic: str, event_type: str) -> list[str]:
    subs = []
    for subscriber, topics in load_topology()["subscriptions"].items():
        if event_type in topics.get(topic, []):
            subs.append(subscriber)
    return subs
