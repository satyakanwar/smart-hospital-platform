"""Failure-recovery drills (case study 7.9). Each drill breaks something on purpose, checks the platform
degrades safely, repairs it and checks recovery. Run against a local platform: python -m pytest tests/resilience"""
from __future__ import annotations

import sys
import time
import uuid
from pathlib import Path
from datetime import datetime, timezone

import pytest

from conftest import Client, doctor_username, eventually, next_slot, register_patient

sys.path.insert(0, str(Path(__file__).parent))
from platform_control import inject, message_state, start, stop  # noqa: E402


def _encounter(reception):
    patient = register_patient(reception, "Drill")
    slot = next_slot(reception, "GMED", today=True)
    appt = reception.post("/appointment/v1/appointments", json={"slot_id": slot["id"], "patient_id": patient["id"]})
    reception.post(f"/appointment/v1/appointments/{appt['id']}/checkin")
    doctor = Client(doctor_username(appt["doctor_id"]))
    enc = eventually(lambda: doctor.get("/emr/v1/encounters", params={"patient_id": patient["id"]}),
                     what="encounter")[0]
    return patient, doctor, enc


def test_lab_service_down_order_is_delivered_once_after_restart(reception, lab):
    patient, doctor, enc = _encounter(reception)
    stop("lab")
    try:
        order = doctor.post(f"/emr/v1/encounters/{enc['id']}/lab-orders", json={"tests": ["HB"]})
        assert order["status"] in ("ordered", "requested"), "EMR accepts the order while the lab is down"
        time.sleep(3)  # the event waits in the lab-service subscription
    finally:
        start("lab")
    got = eventually(lambda: lab.get(f"/lab/v1/lab/orders/{order['id']}"), timeout=40, what="order reaches lab")
    assert got["id"] == order["id"]
    orders = lab.get("/lab/v1/lab/orders", params={"patient_id": patient["id"]})
    items = orders.get("items", orders) if isinstance(orders, dict) else orders
    assert len([o for o in items if o["id"] == order["id"]]) == 1, "no duplicate order"


def test_malformed_event_is_dead_lettered_and_consumer_keeps_working(admin):
    bad = inject("notification-service", "appointment-events", "AppointmentBooked", "{this is not json")
    state = eventually(lambda: (s := message_state("notification-service", bad)) and s[0] == "dead" and s,
                       timeout=20, what="dead-lettered")
    assert state[1] == "EVENT_INVALID"
    dl = admin.get("/notification/v1/ops/dead-letters")
    assert any(m["message_id"] == bad for m in dl), "visible through the operations API"
    # the subscription is not blocked: a schema-invalid but well-formed event behind it is also handled
    bad2 = inject("notification-service", "appointment-events", "AppointmentBooked",
                  _envelope("AppointmentBooked", {"unexpected": True}))  # valid JSON, breaks the schema
    assert eventually(lambda: (s := message_state("notification-service", bad2)) and s[0] == "dead" and s,
                      timeout=20, what="schema-invalid dead-lettered")[1] == "EVENT_INVALID"


def test_redrive_puts_a_dead_letter_back_on_the_subscription(admin):
    bad = inject("notification-service", "appointment-events", "AppointmentBooked", "{still not json")
    eventually(lambda: (s := message_state("notification-service", bad)) and s[0] == "dead", timeout=20)
    admin.post(f"/notification/v1/ops/dead-letters/{bad}/redrive")
    # it is delivered again (delivery count restarts) and, still being invalid, dead-lettered again
    state = eventually(lambda: (s := message_state("notification-service", bad)) and s[0] == "dead" and s[2] == 1
                       and s, timeout=20, what="redelivered")
    assert state[1] == "EVENT_INVALID"


def _envelope(event_type: str, data: dict, event_id: str | None = None) -> dict:
    return {"event_id": event_id or str(uuid.uuid4()), "event_type": event_type, "event_version": 1,
            "occurred_at": datetime.now(timezone.utc).isoformat(), "producer": "resilience-drill",
            "correlation_id": "c-drill", "patient_ref": "p_" + uuid.uuid4().hex[:12], "data": data}


def test_duplicate_event_is_processed_once(reception, billing):
    """At-least-once delivery: the same event delivered twice (different broker message ids) is charged once."""
    patient = register_patient(reception, "Dup")
    env = _envelope("MedicationDispensed", {"prescription_id": str(uuid.uuid4()), "patient_id": patient["id"],
                                            "items": [{"drug_code": "AMOX500", "quantity": 10, "unit_price": 6.5}]})
    m1 = inject("billing-service", "pharmacy-events", "MedicationDispensed", env)
    m2 = inject("billing-service", "pharmacy-events", "MedicationDispensed", env)
    for m in (m1, m2):
        eventually(lambda m=m: (s := message_state("billing-service", m)) and s[0] == "completed", timeout=20,
                   what="delivery completed")
    charges = billing.get("/billing/v1/charges", params={"patient_id": patient["id"]})
    assert len([c for c in charges if c["code"] == "PHARM_AMOX500"]) == 1


def test_dependency_down_fails_fast_and_recovers(reception):
    patient = register_patient(reception, "Dep")
    slot = next_slot(reception, "DERM")
    stop("staff")
    try:
        started = time.time()
        r = reception.req("POST", "/appointment/v1/appointments", json={"slot_id": slot["id"], "patient_id":
                                                                        patient["id"]}, expect=(503, 504))
        assert r.json()["error"]["code"] in ("DEP_UNAVAILABLE", "DEP_TIMEOUT")
        assert time.time() - started < 20, "callers are not left hanging"
    finally:
        start("staff")
    appt = eventually(lambda: reception.req("POST", "/appointment/v1/appointments", expect=(201, 503),
                                            json={"slot_id": slot["id"], "patient_id": patient["id"]}).status_code
                      == 201, timeout=45, what="booking works again after recovery")
    assert appt


@pytest.mark.skipif(True, reason="destructive for the shared local database; run manually: RB drill 'broker down'")
def test_broker_down():  # pragma: no cover - documented manual drill
    pass
