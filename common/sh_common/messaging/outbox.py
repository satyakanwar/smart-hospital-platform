"""Transactional outbox: write the event with the business change, publish it afterwards."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db import utcnow
from ..metrics import M
from ..models import OutboxMessage
from ..telemetry import tracer
from .broker import Broker
from .envelope import EventEnvelope, build_event, topic_for

log = logging.getLogger(__name__)


def publish_event(session: AsyncSession, event_type: str, data: dict[str, Any], *,
                  patient_id: str | None = None, version: int = 1) -> EventEnvelope:
    """Stage an event in the caller's transaction. Nothing is sent until the transaction commits."""
    env = build_event(event_type, data, patient_id=patient_id, version=version)
    session.add(OutboxMessage(event_id=env.event_id, topic=topic_for(event_type), event_type=event_type,
                              payload=env.model_dump(mode="json")))
    return env


class OutboxRelay:
    def __init__(self, sessionmaker: async_sessionmaker, broker: Broker, batch_size: int = 50) -> None:
        self.sessionmaker = sessionmaker
        self.broker = broker
        self.batch_size = batch_size

    async def relay_once(self) -> int:
        sent = 0
        async with self.sessionmaker() as session, session.begin():
            rows = (await session.execute(
                select(OutboxMessage).where(OutboxMessage.status == "pending")
                .order_by(OutboxMessage.created_at).limit(self.batch_size).with_for_update(skip_locked=True)
            )).scalars().all()
            for row in rows:
                with tracer().start_as_current_span("event.publish") as span:
                    span.set_attribute("event_type", row.event_type)
                    span.set_attribute("event_id", row.event_id)
                    try:
                        await self.broker.publish(row.topic, row.event_type, row.event_id, row.payload,
                                                  row.payload.get("correlation_id", ""))
                    except Exception as exc:  # broker down: keep the row pending and retry later
                        row.attempts += 1
                        row.last_error = f"EVENT_PUBLISH_FAILED: {type(exc).__name__}"
                        span.set_attribute("error.code", "EVENT_PUBLISH_FAILED")
                        log.warning("event.publish_failed", extra={"event_type": row.event_type,
                                                                   "error_code": "EVENT_PUBLISH_FAILED"})
                        break
                    row.status = "sent"
                    row.sent_at = utcnow()
                    sent += 1
                    M.events_published().add(1, {"event_type": row.event_type,
                                                 "service": _svc()})
        return sent

    async def backlog(self) -> int:
        async with self.sessionmaker() as session:
            return int((await session.execute(
                select(func.count()).select_from(OutboxMessage).where(OutboxMessage.status == "pending"))).scalar())

    async def run(self, stop: asyncio.Event, interval: float) -> None:
        while not stop.is_set():
            try:
                n = await self.relay_once()
                M.outbox_backlog().set(await self.backlog(), {"service": _svc()})
            except Exception:
                log.exception("outbox.relay_error")
                n = 0
            if n == 0:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=interval)
                except asyncio.TimeoutError:
                    pass


def _svc() -> str:
    from ..config import get_settings

    return get_settings().service_name
