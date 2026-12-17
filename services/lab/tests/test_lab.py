from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from sh_common.messaging import build_event
from sh_common.models import OutboxMessage
from sh_common.testing import auth

from app.events import mark_late_alerts
from app.models import CriticalAlert, TestDefinition
from app.rules import flag_value

TECH = auth("lab_technician", sub="u-tech")
DOC = auth("doctor", sub="u-doc", staff_id="doc-1")
K = {"code": "K", "name": "Potassium", "test_group": "biochemistry", "unit": "mmol/L", "ref_low": 3.5,
     "ref_high": 5.1, "critical_low": 2.5, "critical_high": 6.5, "price": 250}
HB = {"code": "HB", "name": "Haemoglobin", "test_group": "haematology", "unit": "g/dL", "ref_low": 12.0,
      "ref_high": 16.0, "critical_low": 7.0, "critical_high": 20.0, "price": 150}


def test_flag_rules():
    t = TestDefinition(**K)
    assert flag_value(t, 4.0) == ("normal", False)
    assert flag_value(t, 3.2) == ("low", False)
    assert flag_value(t, 5.6) == ("high", False)
    assert flag_value(t, 6.8) == ("critical_high", True)
    assert flag_value(t, 2.5) == ("critical_low", True)


async def order(state, order_id, tests):
    ev = build_event("LabOrdered", {"order_id": order_id, "patient_id": "pat-1", "encounter_id": "enc-1",
                                    "tests": tests, "priority": "urgent", "ordering_doctor_id": "doc-1"},
                     patient_id="pat-1", producer="emr-service")
    await state.broker.publish("emr-events", "LabOrdered", ev.event_id, ev.model_dump(mode="json"), ev.correlation_id)
    await state.consumer.drain()


@pytest.fixture(scope="module", autouse=True)
async def catalog(client):
    for t in (K, HB):
        assert (await client.put(f"/v1/tests/{t['code']}", json=t, headers=auth("admin"))).status_code == 200


async def test_normal_and_abnormal_results(client, state):
    await order(state, "ord-1", ["HB", "K"])
    wl = (await client.get("/v1/lab/orders", params={"status": "ordered"}, headers=TECH)).json()
    assert [o["id"] for o in wl] == ["ord-1"]
    assert (await client.post("/v1/lab/orders/ord-1/collect", headers=TECH)).status_code == 200
    r = await client.post("/v1/lab/orders/ord-1/results", headers=TECH,
                          json={"results": [{"test_code": "HB", "value": 11.2}, {"test_code": "K", "value": 4.1}]})
    assert r.status_code == 200, r.text
    flags = {x["test_code"]: x["flag"] for x in r.json()["results"]}
    assert flags == {"HB": "low", "K": "normal"}


async def test_t4_critical_value_raises_event_and_alert(client, state):
    await order(state, "ord-2", ["K"])
    r = await client.post("/v1/lab/orders/ord-2/results", headers=TECH, json={"results": [{"test_code": "K",
                                                                                          "value": 7.1}]})
    assert r.json()["results"][0]["critical"] is True
    async with state.db.sessionmaker() as s:
        evs = (await s.execute(select(OutboxMessage).where(
            OutboxMessage.event_type == "CriticalLabValueDetected"))).scalars().all()
    assert len(evs) == 1 and "7.1" not in str(evs[0].payload)  # identifiers and flags only
    alerts = (await client.get("/v1/lab/alerts", headers=DOC)).json()
    assert alerts[0]["status"] == "sent" and alerts[0]["test_code"] == "K"
    ack = await client.post(f"/v1/lab/alerts/{alerts[0]['id']}/acknowledge", headers=DOC)
    assert ack.json()["status"] == "acknowledged"


async def test_late_alert_watchdog(client, state):
    await order(state, "ord-3", ["K"])
    await client.post("/v1/lab/orders/ord-3/results", headers=TECH, json={"results": [{"test_code": "K",
                                                                                      "value": 2.1}]})
    async with state.db.sessionmaker() as s, s.begin():
        await s.execute(update(CriticalAlert).where(CriticalAlert.order_id == "ord-3").values(
            detected_at=datetime.now(timezone.utc) - timedelta(hours=1)))
    assert await mark_late_alerts(state.db.sessionmaker) == 1
    late = (await client.get("/v1/lab/alerts", params={"status": "late"}, headers=auth("admin"))).json()
    assert late[0]["order_id"] == "ord-3"


async def test_results_hidden_from_patient_until_released(client, state):
    pat = auth("patient", patient_id="pat-1")
    assert (await client.get("/v1/lab/orders/ord-1", headers=pat)).status_code == 403
    assert (await client.get("/v1/lab/orders", headers=pat)).json() == []
    rel = await client.post("/v1/lab/orders/ord-1/release", headers=DOC)
    assert rel.status_code == 200
    assert (await client.get("/v1/lab/orders/ord-1", headers=pat)).status_code == 200
    assert (await client.get("/v1/lab/orders/ord-1", headers=auth("patient", patient_id="pat-2"))).status_code == 403


async def test_validation_rules(client, state):
    await order(state, "ord-4", ["HB"])
    r = await client.post("/v1/lab/orders/ord-4/results", headers=TECH,
                          json={"results": [{"test_code": "K", "value": 4}]})
    assert r.status_code == 422
    assert (await client.post("/v1/lab/orders/ord-4/results", headers=DOC,
                              json={"results": [{"test_code": "HB", "value": 13}]})).status_code == 403


async def test_poison_event_dead_lettered(client, state):
    ev = build_event("LabOrdered", {"order_id": "ord-x", "patient_id": "p", "tests": [],
                                    "ordering_doctor_id": "d"}, producer="emr-service")
    await state.broker.publish("emr-events", "LabOrdered", ev.event_id, ev.model_dump(mode="json"), ev.correlation_id)
    await state.consumer.drain()
    assert any(d["message_id"] == ev.event_id for d in await state.broker.list_dead_letters("lab-service"))


async def test_stats(client):
    s = (await client.get("/v1/lab/stats", headers=auth("admin"))).json()
    assert s["resulted_today"] >= 3 and "biochemistry" in s["turnaround_by_group"]
