from datetime import date, timedelta

import pytest
from sqlalchemy import select

from sh_common.errors import DependencyUnavailable
from sh_common.messaging import build_event
from sh_common.models import OutboxMessage
from sh_common.testing import auth

import app.events as events

PH = auth("pharmacist", sub="u-ph")
DRUGS = [
    {"code": "AMOX500", "name": "Amoxicillin 500 mg", "generic_name": "amoxicillin", "drug_class": "penicillin",
     "form": "capsule", "strength": "500 mg", "dose_unit": "mg", "max_daily_dose": 3000, "unit_price": 6.5,
     "reorder_level": 20},
    {"code": "WARF5", "name": "Warfarin 5 mg", "generic_name": "warfarin", "drug_class": "anticoagulant",
     "form": "tablet", "strength": "5 mg", "dose_unit": "mg", "max_daily_dose": 15, "unit_price": 3.0,
     "reorder_level": 10},
    {"code": "IBU400", "name": "Ibuprofen 400 mg", "generic_name": "ibuprofen", "drug_class": "nsaid",
     "form": "tablet", "strength": "400 mg", "dose_unit": "mg", "max_daily_dose": 2400, "unit_price": 2.0,
     "reorder_level": 10},
]


class FakeEMR:
    allergies = []

    async def get(self, path, **kw):
        return FakeEMR.allergies


class DownEMR:
    async def get(self, path, **kw):
        raise DependencyUnavailable("emr down")


@pytest.fixture(scope="module", autouse=True)
async def formulary(client):
    for d in DRUGS:
        assert (await client.put(f"/v1/drugs/{d['code']}", json=d, headers=PH)).status_code == 200
    exp = (date.today() + timedelta(days=200)).isoformat()
    for code, qty in (("AMOX500", 30), ("WARF5", 100), ("IBU400", 100)):
        r = await client.post("/v1/stock/receive", headers=PH, json={"drug_code": code, "batch_no": f"B-{code}",
                                                                     "quantity": qty, "expiry_date": exp})
        assert r.status_code == 201
    r = await client.post("/v1/interactions", headers=PH, json={
        "drug_a": "warfarin", "drug_b": "nsaid", "severity": "major",
        "description": "NSAIDs increase bleeding risk with warfarin", "source": "CityCare Medication Reference 4.2"})
    assert r.status_code == 201


async def issue(state, rx_id, items, monkeypatch, emr=FakeEMR):
    monkeypatch.setattr(events, "emr_client", lambda: emr())
    ev = build_event("PrescriptionIssued", {"prescription_id": rx_id, "patient_id": "pat-1", "encounter_id": "e-1",
                                            "prescriber_id": "doc-1", "items": items},
                     patient_id="pat-1", producer="emr-service")
    await state.broker.publish("emr-events", "PrescriptionIssued", ev.event_id, ev.model_dump(mode="json"),
                               ev.correlation_id)
    await state.consumer.drain()



def item(code, dose, freq, qty):
    return {"drug_code": code, "dose_amount": dose, "dose_unit": "mg", "frequency_per_day": freq,
            "duration_days": 5, "quantity": qty}


async def test_t6_allergy_conflict_warns_with_source(client, state, monkeypatch):
    FakeEMR.allergies = [{"substance": "Penicillin", "severity": "severe"}]
    await issue(state, "rx-1", [item("AMOX500", 500, 3, 15)], monkeypatch)
    q = (await client.get("/v1/pharmacy/queue/rx-1", headers=PH)).json()
    allergy = [w for w in q["safety_warnings"] if w["type"] == "allergy"]
    assert allergy and allergy[0]["source"] == "EMR allergy record"
    no_reason = await client.post("/v1/pharmacy/queue/rx-1/verify", headers=PH, json={"decision": "approve"})
    assert no_reason.status_code == 422
    rej = await client.post("/v1/pharmacy/queue/rx-1/verify", headers=PH, json={"decision": "reject"})
    assert rej.json()["status"] == "rejected"


async def test_interaction_and_dose_rules(client, state, monkeypatch):
    FakeEMR.allergies = []
    await issue(state, "rx-2", [item("WARF5", 10, 2, 10), item("IBU400", 400, 3, 15)], monkeypatch)
    q = (await client.get("/v1/pharmacy/queue/rx-2", headers=PH)).json()
    types = {w["type"] for w in q["safety_warnings"]}
    assert {"interaction", "dose"} <= types
    inter = next(w for w in q["safety_warnings"] if w["type"] == "interaction")
    assert inter["source"] == "CityCare Medication Reference 4.2"


async def test_emr_down_flags_manual_allergy_check(client, state, monkeypatch):
    await issue(state, "rx-3", [item("IBU400", 400, 3, 15)], monkeypatch, emr=DownEMR)
    q = (await client.get("/v1/pharmacy/queue/rx-3", headers=PH)).json()
    assert any(w["type"] == "allergy_check_unavailable" for w in q["safety_warnings"])


async def test_dispense_reduces_stock_fefo_and_raises_reorder(client, state, monkeypatch):
    FakeEMR.allergies = []
    await issue(state, "rx-4", [item("AMOX500", 500, 3, 15)], monkeypatch)
    assert (await client.post("/v1/pharmacy/queue/rx-4/dispense", headers=PH)).status_code == 422  # not verified
    v = await client.post("/v1/pharmacy/queue/rx-4/verify", headers=PH, json={"decision": "approve"})
    assert v.status_code == 200, v.text
    d = await client.post("/v1/pharmacy/queue/rx-4/dispense", headers=PH)
    assert d.status_code == 200 and d.json()["status"] == "dispensed"
    levels = {s["drug_code"]: s for s in (await client.get("/v1/stock", headers=PH)).json()}
    assert levels["AMOX500"]["on_hand"] == 15 and levels["AMOX500"]["below_reorder"] is True
    async with state.db.sessionmaker() as s:
        types = [r.event_type for r in (await s.execute(select(OutboxMessage))).scalars()]
    assert "MedicationDispensed" in types and "StockBelowReorderLevel" in types


async def test_insufficient_stock(client, state, monkeypatch):
    await issue(state, "rx-5", [item("AMOX500", 500, 1, 500)], monkeypatch)
    await client.post("/v1/pharmacy/queue/rx-5/verify", headers=PH,
                      json={"decision": "approve", "override_reason": "Partial supply agreed with prescriber"})
    r = await client.post("/v1/pharmacy/queue/rx-5/dispense", headers=PH)
    assert r.status_code == 409 and r.json()["error"]["code"] == "STOCK_INSUFFICIENT"


async def test_only_pharmacist_dispenses(client):
    assert (await client.get("/v1/pharmacy/queue", headers=auth("doctor"))).status_code == 403
