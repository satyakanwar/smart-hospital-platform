"""Broker abstraction with two backends.

* ServiceBusBroker - Azure Service Bus in Azure (managed identity) or the Service Bus emulator.
* PgBroker         - a PostgreSQL-backed broker for local development and CI. It keeps the same
                     semantics the platform relies on: topic fan-out to filtered subscriptions,
                     peek-lock with lock expiry, delivery count, duplicate detection by message id,
                     dead-letter queue and re-drive.
"""
from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from ..config import get_settings
from .envelope import subscribers_of, subscriptions_for

log = logging.getLogger(__name__)


@dataclass
class ReceivedMessage:
    id: str
    topic: str
    subscriber: str
    event_type: str
    body: dict[str, Any] | None
    raw_body: str
    delivery_count: int
    enqueued_at: datetime
    handle: Any = field(default=None, repr=False)


class Broker(ABC):
    @abstractmethod
    async def publish(self, topic: str, event_type: str, message_id: str, body: dict, correlation_id: str) -> None: ...

    @abstractmethod
    async def receive(self, subscriber: str, max_messages: int = 20) -> list[ReceivedMessage]: ...

    @abstractmethod
    async def complete(self, msg: ReceivedMessage) -> None: ...

    @abstractmethod
    async def abandon(self, msg: ReceivedMessage, error: str) -> bool:
        """Return True when the message was moved to the dead-letter queue."""

    @abstractmethod
    async def dead_letter(self, msg: ReceivedMessage, reason: str, description: str) -> None: ...

    @abstractmethod
    async def list_dead_letters(self, subscriber: str, limit: int = 50) -> list[dict]: ...

    @abstractmethod
    async def redrive(self, subscriber: str, message_id: str) -> bool: ...

    @abstractmethod
    async def stats(self, subscriber: str | None = None) -> list[dict]: ...

    async def ping(self) -> None:  # pragma: no cover - overridden
        return None

    async def close(self) -> None:  # pragma: no cover - overridden
        return None


# ---------------------------------------------------------------------------------------------
# PostgreSQL broker (local development)
# ---------------------------------------------------------------------------------------------
BROKER_DDL = [
    """CREATE TABLE IF NOT EXISTS broker_messages (
        seq BIGSERIAL PRIMARY KEY,
        topic VARCHAR(80) NOT NULL,
        subscriber VARCHAR(80) NOT NULL,
        message_id VARCHAR(64) NOT NULL,
        event_type VARCHAR(80) NOT NULL,
        correlation_id VARCHAR(64),
        body TEXT NOT NULL,
        state VARCHAR(16) NOT NULL DEFAULT 'active',
        delivery_count INT NOT NULL DEFAULT 0,
        enqueued_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        visible_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        lock_until TIMESTAMPTZ,
        dead_letter_reason VARCHAR(80),
        dead_letter_description TEXT,
        completed_at TIMESTAMPTZ,
        CONSTRAINT uq_broker_dedup UNIQUE (subscriber, topic, message_id)
    )""",
    "CREATE INDEX IF NOT EXISTS ix_broker_ready ON broker_messages (subscriber, state, visible_at)",
]


class PgBroker(Broker):
    def __init__(self, url: str, max_delivery_count: int = 10, lock_seconds: int = 30) -> None:
        self.engine: AsyncEngine = create_async_engine(url, pool_size=3, max_overflow=3, pool_pre_ping=True)
        self.max_delivery = max_delivery_count
        self.lock_seconds = lock_seconds
        self._ready = False

    async def _ensure(self) -> None:
        if self._ready:
            return
        async with self.engine.begin() as conn:
            await conn.execute(text("SELECT pg_advisory_xact_lock(424242)"))
            for stmt in BROKER_DDL:
                await conn.execute(text(stmt))
        self._ready = True

    async def ping(self) -> None:
        await self._ensure()
        async with self.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    async def publish(self, topic, event_type, message_id, body, correlation_id) -> None:
        await self._ensure()
        subscribers = subscribers_of(topic, event_type)
        if not subscribers:
            return
        payload = json.dumps(body, default=str)
        async with self.engine.begin() as conn:
            for sub in subscribers:
                await conn.execute(text(
                    "INSERT INTO broker_messages (topic, subscriber, message_id, event_type, correlation_id, body) "
                    "VALUES (:t, :s, :m, :e, :c, :b) ON CONFLICT ON CONSTRAINT uq_broker_dedup DO NOTHING"),
                    {"t": topic, "s": sub, "m": message_id, "e": event_type, "c": correlation_id, "b": payload})

    async def publish_raw(self, topic: str, subscriber: str, message_id: str, event_type: str, raw: str) -> None:
        """Test and drill helper: inject a raw (possibly malformed) message for one subscriber."""
        await self._ensure()
        async with self.engine.begin() as conn:
            await conn.execute(text(
                "INSERT INTO broker_messages (topic, subscriber, message_id, event_type, body) "
                "VALUES (:t, :s, :m, :e, :b) ON CONFLICT ON CONSTRAINT uq_broker_dedup DO NOTHING"),
                {"t": topic, "s": subscriber, "m": message_id, "e": event_type, "b": raw})

    async def receive(self, subscriber, max_messages=20) -> list[ReceivedMessage]:
        await self._ensure()
        async with self.engine.begin() as conn:
            rows = (await conn.execute(text(
                """UPDATE broker_messages SET state='locked', delivery_count=delivery_count+1,
                       lock_until=now() + make_interval(secs => :lock)
                   WHERE seq IN (
                       SELECT seq FROM broker_messages
                       WHERE subscriber=:s AND visible_at <= now()
                         AND (state='active' OR (state='locked' AND lock_until < now()))
                       ORDER BY seq FOR UPDATE SKIP LOCKED LIMIT :n)
                   RETURNING seq, topic, subscriber, message_id, event_type, body, delivery_count, enqueued_at"""),
                {"s": subscriber, "n": max_messages, "lock": self.lock_seconds})).mappings().all()
        out = []
        for r in sorted(rows, key=lambda x: x["seq"]):
            try:
                body = json.loads(r["body"])
            except (ValueError, TypeError):
                body = None
            out.append(ReceivedMessage(id=r["message_id"], topic=r["topic"], subscriber=r["subscriber"],
                                       event_type=r["event_type"], body=body, raw_body=r["body"],
                                       delivery_count=r["delivery_count"], enqueued_at=r["enqueued_at"],
                                       handle=r["seq"]))
        return out

    async def complete(self, msg) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(text("UPDATE broker_messages SET state='completed', completed_at=now(), "
                                    "lock_until=NULL WHERE seq=:q"), {"q": msg.handle})

    async def abandon(self, msg, error) -> bool:
        if msg.delivery_count >= self.max_delivery:
            await self.dead_letter(msg, "MaxDeliveryCountExceeded", error[:500])
            return True
        backoff = min(2 ** msg.delivery_count, 60)
        async with self.engine.begin() as conn:
            await conn.execute(text(
                "UPDATE broker_messages SET state='active', lock_until=NULL, "
                "visible_at=now() + make_interval(secs => :b) WHERE seq=:q"), {"q": msg.handle, "b": backoff})
        return False

    async def dead_letter(self, msg, reason, description) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(text(
                "UPDATE broker_messages SET state='dead', lock_until=NULL, dead_letter_reason=:r, "
                "dead_letter_description=:d WHERE seq=:q"), {"q": msg.handle, "r": reason, "d": description[:500]})

    async def list_dead_letters(self, subscriber, limit=50) -> list[dict]:
        await self._ensure()
        async with self.engine.connect() as conn:
            rows = (await conn.execute(text(
                "SELECT message_id, topic, event_type, delivery_count, enqueued_at, dead_letter_reason, "
                "dead_letter_description FROM broker_messages WHERE subscriber=:s AND state='dead' "
                "ORDER BY seq DESC LIMIT :n"), {"s": subscriber, "n": limit})).mappings().all()
        return [dict(r) for r in rows]

    async def redrive(self, subscriber, message_id) -> bool:
        async with self.engine.begin() as conn:
            res = await conn.execute(text(
                "UPDATE broker_messages SET state='active', delivery_count=0, visible_at=now(), "
                "dead_letter_reason=NULL, dead_letter_description=NULL "
                "WHERE subscriber=:s AND message_id=:m AND state='dead'"), {"s": subscriber, "m": message_id})
        return res.rowcount > 0

    async def stats(self, subscriber=None) -> list[dict]:
        await self._ensure()
        q = ("SELECT subscriber, topic, "
             "count(*) FILTER (WHERE state IN ('active','locked')) AS active, "
             "count(*) FILTER (WHERE state='dead') AS dead_lettered, "
             "COALESCE(EXTRACT(EPOCH FROM now() - min(enqueued_at) FILTER (WHERE state IN ('active','locked'))),0) "
             "AS oldest_age_s FROM broker_messages {} GROUP BY subscriber, topic ORDER BY subscriber, topic")
        async with self.engine.connect() as conn:
            if subscriber:
                rows = (await conn.execute(text(q.format("WHERE subscriber=:s")), {"s": subscriber})).mappings().all()
            else:
                rows = (await conn.execute(text(q.format("")))).mappings().all()
        return [{**dict(r), "oldest_age_s": float(r["oldest_age_s"])} for r in rows]

    async def close(self) -> None:
        await self.engine.dispose()


# ---------------------------------------------------------------------------------------------
# Azure Service Bus broker
# ---------------------------------------------------------------------------------------------
class ServiceBusBroker(Broker):
    """Uses managed identity (namespace) in Azure, or a connection string for the local emulator."""

    def __init__(self, namespace: str | None, connection_string: str | None) -> None:
        from azure.servicebus.aio import ServiceBusClient

        if connection_string:
            self.client = ServiceBusClient.from_connection_string(connection_string)
        elif namespace:
            from azure.identity.aio import DefaultAzureCredential

            self.client = ServiceBusClient(fully_qualified_namespace=namespace, credential=DefaultAzureCredential())
        else:
            raise ValueError("CONFIG_ERROR: SERVICEBUS_NAMESPACE or SERVICEBUS_CONNECTION_STRING is required")
        self._senders: dict[str, Any] = {}
        self._receivers: dict[tuple[str, str], Any] = {}

    async def _sender(self, topic: str):
        if topic not in self._senders:
            self._senders[topic] = self.client.get_topic_sender(topic_name=topic)
        return self._senders[topic]

    async def _receiver(self, topic: str, subscriber: str):
        key = (topic, subscriber)
        if key not in self._receivers:
            self._receivers[key] = self.client.get_subscription_receiver(topic_name=topic, subscription_name=subscriber)
        return self._receivers[key]

    async def publish(self, topic, event_type, message_id, body, correlation_id) -> None:
        from azure.servicebus import ServiceBusMessage

        sender = await self._sender(topic)
        await sender.send_messages(ServiceBusMessage(
            json.dumps(body, default=str), message_id=message_id, correlation_id=correlation_id,
            content_type="application/json", application_properties={"event_type": event_type}))

    async def receive(self, subscriber, max_messages=20) -> list[ReceivedMessage]:
        out: list[ReceivedMessage] = []
        for topic in subscriptions_for(subscriber):
            receiver = await self._receiver(topic, subscriber)
            batch = await receiver.receive_messages(max_message_count=max_messages, max_wait_time=1)
            for m in batch:
                raw = b"".join(m.body).decode() if not isinstance(m.body, (bytes, str)) else (
                    m.body.decode() if isinstance(m.body, bytes) else m.body)
                try:
                    body = json.loads(raw)
                except ValueError:
                    body = None
                props = {k.decode() if isinstance(k, bytes) else k: (v.decode() if isinstance(v, bytes) else v)
                         for k, v in (m.application_properties or {}).items()}
                out.append(ReceivedMessage(
                    id=m.message_id, topic=topic, subscriber=subscriber, event_type=props.get("event_type", ""),
                    body=body, raw_body=raw, delivery_count=m.delivery_count,
                    enqueued_at=m.enqueued_time_utc or datetime.now(timezone.utc), handle=(receiver, m)))
        return out

    async def complete(self, msg) -> None:
        receiver, m = msg.handle
        await receiver.complete_message(m)

    async def abandon(self, msg, error) -> bool:
        receiver, m = msg.handle
        # Service Bus moves the message to the DLQ itself once MaxDeliveryCount is reached.
        await receiver.abandon_message(m)
        return msg.delivery_count >= get_settings().max_delivery_count

    async def dead_letter(self, msg, reason, description) -> None:
        receiver, m = msg.handle
        await receiver.dead_letter_message(m, reason=reason, error_description=description[:500])

    async def list_dead_letters(self, subscriber, limit=50) -> list[dict]:
        from azure.servicebus import ServiceBusSubQueue

        rows = []
        for topic in subscriptions_for(subscriber):
            dlq = self.client.get_subscription_receiver(topic_name=topic, subscription_name=subscriber,
                                                        sub_queue=ServiceBusSubQueue.DEAD_LETTER)
            async with dlq:
                for m in await dlq.peek_messages(max_message_count=limit):
                    rows.append({"message_id": m.message_id, "topic": topic,
                                 "event_type": (m.application_properties or {}).get(b"event_type", b"").decode(),
                                 "delivery_count": m.delivery_count, "enqueued_at": m.enqueued_time_utc,
                                 "dead_letter_reason": m.dead_letter_reason,
                                 "dead_letter_description": m.dead_letter_error_description})
        return rows

    async def redrive(self, subscriber, message_id) -> bool:
        from azure.servicebus import ServiceBusMessage, ServiceBusSubQueue

        for topic in subscriptions_for(subscriber):
            dlq = self.client.get_subscription_receiver(topic_name=topic, subscription_name=subscriber,
                                                        sub_queue=ServiceBusSubQueue.DEAD_LETTER)
            async with dlq:
                for m in await dlq.receive_messages(max_message_count=50, max_wait_time=2):
                    if m.message_id == message_id:
                        sender = await self._sender(topic)
                        await sender.send_messages(ServiceBusMessage(
                            b"".join(m.body), message_id=f"{message_id}-redrive", correlation_id=m.correlation_id,
                            application_properties=m.application_properties))
                        await dlq.complete_message(m)
                        return True
                    await dlq.abandon_message(m)
        return False

    async def stats(self, subscriber=None) -> list[dict]:
        # Queue depth and dead-letter counts come from Azure Monitor metrics for Service Bus.
        return []

    async def ping(self) -> None:
        return None

    async def close(self) -> None:
        for s in self._senders.values():
            await s.close()
        for r in self._receivers.values():
            await r.close()
        await self.client.close()


class NullBroker(Broker):
    """Used by services that neither publish nor consume (or when messaging is switched off)."""

    async def publish(self, *a, **k): return None
    async def receive(self, *a, **k): return []
    async def complete(self, *a, **k): return None
    async def abandon(self, *a, **k): return False
    async def dead_letter(self, *a, **k): return None
    async def list_dead_letters(self, *a, **k): return []
    async def redrive(self, *a, **k): return False
    async def stats(self, *a, **k): return []


def create_broker() -> Broker:
    s = get_settings()
    if s.messaging_backend == "servicebus":
        return ServiceBusBroker(s.servicebus_namespace, s.servicebus_connection_string)
    if s.messaging_backend == "pg":
        return PgBroker(s.broker_database_url, max_delivery_count=s.max_delivery_count)
    return NullBroker()
