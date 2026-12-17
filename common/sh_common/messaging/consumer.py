"""Idempotent event consumer base: validate, de-duplicate, continue the trace, settle or dead-letter."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Awaitable, Callable

from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..config import get_settings
from ..context import correlation_id_var
from ..metrics import M
from ..models import FailedWork, ProcessedEvent
from ..telemetry import tracer
from .broker import Broker, ReceivedMessage
from .envelope import EventEnvelope

log = logging.getLogger(__name__)

Handler = Callable[[AsyncSession, EventEnvelope], Awaitable[None]]


class PoisonMessage(Exception):
    """Raised by a handler when retrying can never succeed (bad data). The message is dead-lettered."""


class EventConsumer:
    def __init__(self, sessionmaker: async_sessionmaker, broker: Broker, subscriber: str,
                 handlers: dict[str, Handler]) -> None:
        self.sessionmaker = sessionmaker
        self.broker = broker
        self.subscriber = subscriber
        self.handlers = handlers

    async def _record_failure(self, msg: ReceivedMessage, code: str, detail: str) -> None:
        M.events_dead_lettered().add(1, {"event_type": msg.event_type or "unknown", "service": self.subscriber})
        log.error("event.dead_lettered", extra={"event_type": msg.event_type, "error_code": code,
                                                 "event_id": msg.id, "delivery_count": msg.delivery_count})
        async with self.sessionmaker() as session, session.begin():
            session.add(FailedWork(kind="dead_letter", reference=f"{msg.topic}/{msg.id}", error_code=code,
                                   detail=detail[:500]))

    async def handle(self, msg: ReceivedMessage) -> str:
        """Returns the outcome: processed, duplicate, ignored, dead_lettered or retry."""
        try:
            if msg.body is None:
                raise ValueError("body is not valid JSON")
            env = EventEnvelope.model_validate(msg.body)
            if get_settings().validate_contracts:
                from ..contracts import contract_errors

                errors = [e for e in contract_errors(msg.body) if not e.startswith("no schema")]
                if errors:
                    raise ValueError("; ".join(errors)[:300])
        except (ValidationError, ValueError) as exc:
            await self.broker.dead_letter(msg, "EVENT_INVALID", str(exc)[:300])
            await self._record_failure(msg, "EVENT_INVALID", str(exc))
            return "dead_lettered"

        handler = self.handlers.get(env.event_type)
        if handler is None:
            await self.broker.complete(msg)
            return "ignored"

        correlation_id_var.set(env.correlation_id)
        ctx = TraceContextTextMapPropagator().extract({"traceparent": env.traceparent} if env.traceparent else {})
        with tracer().start_as_current_span("event.consume", context=ctx) as span:
            span.set_attribute("event_type", env.event_type)
            span.set_attribute("event_id", env.event_id)
            span.set_attribute("delivery_count", msg.delivery_count)
            try:
                async with self.sessionmaker() as session, session.begin():
                    if await session.get(ProcessedEvent, env.event_id) is not None:
                        outcome = "duplicate"
                    else:
                        await handler(session, env)
                        session.add(ProcessedEvent(event_id=env.event_id, event_type=env.event_type))
                        outcome = "processed"
            except IntegrityError:
                outcome = "duplicate"  # a concurrent replica applied the same event first
            except PoisonMessage as exc:
                await self.broker.dead_letter(msg, "EVENT_POISON", str(exc))
                await self._record_failure(msg, "EVENT_DEAD_LETTER", str(exc))
                return "dead_lettered"
            except Exception as exc:
                span.record_exception(exc)
                log.warning("event.handler_failed", extra={"event_type": env.event_type, "event_id": env.event_id,
                                                           "delivery_count": msg.delivery_count,
                                                           "error_code": type(exc).__name__})
                dead = await self.broker.abandon(msg, f"{type(exc).__name__}: {exc}")
                if dead:
                    await self._record_failure(msg, "EVENT_DEAD_LETTER", f"{type(exc).__name__}: {exc}")
                    return "dead_lettered"
                return "retry"

        await self.broker.complete(msg)
        M.events_consumed().add(1, {"event_type": env.event_type, "service": self.subscriber})
        latency = (datetime.now(timezone.utc) - env.occurred_at).total_seconds() * 1000
        M.events_latency_ms().record(max(latency, 0), {"event_type": env.event_type})
        log.info("event.consumed", extra={"event_type": env.event_type, "event_id": env.event_id,
                                          "outcome": outcome})
        return outcome

    async def process_once(self, max_messages: int = 20) -> int:
        msgs = await self.broker.receive(self.subscriber, max_messages)
        for msg in msgs:
            await self.handle(msg)
        return len(msgs)

    async def drain(self, rounds: int = 20) -> None:
        """Test helper: process until nothing is immediately available."""
        for _ in range(rounds):
            if await self.process_once() == 0:
                return

    async def run(self, stop: asyncio.Event) -> None:
        interval = get_settings().consumer_poll_interval_s
        while not stop.is_set():
            try:
                n = await self.process_once()
            except Exception:
                log.exception("consumer.loop_error")
                n = 0
            if n == 0:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=interval)
                except asyncio.TimeoutError:
                    pass
