"""Local broker semantics that the platform relies on (mirrors Azure Service Bus behaviour)."""
import uuid

import pytest

from sh_common.http_client import CircuitBreaker
from sh_common.messaging.broker import PgBroker

TOPIC, EVENT = "appointment-events", "AppointmentBooked"


@pytest.fixture
async def broker(broker_url):
    b = PgBroker(broker_url, max_delivery_count=3)
    await b._ensure()
    async with b.engine.begin() as conn:
        from sqlalchemy import text
        await conn.execute(text("TRUNCATE broker_messages"))
    yield b
    await b.close()


async def test_fan_out_to_every_subscription_and_dedup(broker):
    mid = str(uuid.uuid4())
    for _ in range(2):  # the same message id twice is stored once per subscriber
        await broker.publish(TOPIC, EVENT, mid, {"event_type": EVENT}, "c-1")
    stats = {s["subscriber"]: s["active"] for s in await broker.stats()}
    from sh_common.messaging.envelope import subscribers_of
    expected = set(subscribers_of(TOPIC, EVENT))
    assert len(expected) >= 2 and set(stats) == expected
    assert all(v == 1 for v in stats.values())


async def test_peek_lock_hides_message_until_completed(broker):
    await broker.publish(TOPIC, EVENT, str(uuid.uuid4()), {"x": 1}, "c-2")
    first = await broker.receive("notification-service")
    assert len(first) == 1 and await broker.receive("notification-service") == []
    await broker.complete(first[0])
    assert [s for s in await broker.stats("notification-service") if s["active"]] == []


async def test_max_delivery_dead_letters_and_redrive(broker):
    mid = str(uuid.uuid4())
    await broker.publish(TOPIC, EVENT, mid, {"x": 1}, "c-3")
    from sqlalchemy import text
    for attempt in range(3):
        msgs = await broker.receive("notification-service")
        assert msgs and msgs[0].delivery_count == attempt + 1
        dead = await broker.abandon(msgs[0], "handler failed")
        async with broker.engine.begin() as conn:  # skip the back-off wait in tests
            await conn.execute(text("UPDATE broker_messages SET visible_at = now()"))
    assert dead is True
    dl = await broker.list_dead_letters("notification-service")
    assert dl[0]["message_id"] == mid and dl[0]["dead_letter_reason"] == "MaxDeliveryCountExceeded"
    assert await broker.redrive("notification-service", mid) is True
    again = await broker.receive("notification-service")
    assert again[0].id == mid and again[0].delivery_count == 1


async def test_malformed_body_is_delivered_as_raw_for_dead_lettering(broker):
    await broker.publish_raw(TOPIC, "notification-service", "bad-1", EVENT, "{not json")
    msg = (await broker.receive("notification-service"))[0]
    assert msg.body is None and msg.raw_body == "{not json"


def test_circuit_breaker_opens_and_half_opens(monkeypatch):
    import sh_common.http_client as hc
    now = [1000.0]
    monkeypatch.setattr(hc.time, "monotonic", lambda: now[0])
    cb = CircuitBreaker("lab", threshold=3, reset_s=30)
    for _ in range(3):
        cb.failure()
    assert cb.allow() is False
    now[0] += 31
    assert cb.allow() is True  # half-open probe
    cb.success()
    assert cb.allow() is True and cb.failures == 0
