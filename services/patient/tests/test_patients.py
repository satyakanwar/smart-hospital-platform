import pytest
from sqlalchemy import select, text

from sh_common.errors import DependencyUnavailable
from sh_common.models import AuditRecord, OutboxMessage
from sh_common.testing import auth

import app.api.patients as api

NEW = {"first_name": "Asha", "last_name": "Verma", "date_of_birth": "1990-04-12", "sex": "female",
       "phone": "+91 98450 11111", "email": "asha.verma@citycare-demo.in", "insurance_provider": "SafeCare",
       "insurance_number": "SC-1001",
       "consents": [{"consent_type": "treatment", "granted": True},
                    {"consent_type": "communications", "granted": True}]}


@pytest.fixture(scope="module")
async def patient(client):
    r = await client.post("/v1/patients", json=NEW, headers=auth("receptionist"))
    assert r.status_code == 201, r.text
    return r.json()


async def test_register_publishes_event_without_pii(patient, state):
    assert patient["mrn"].startswith("CC") and len(patient["consents"]) == 2
    async with state.db.sessionmaker() as s:
        row = (await s.execute(select(OutboxMessage).where(OutboxMessage.event_type == "PatientRegistered"))).scalars().first()
    assert row is not None
    payload = str(row.payload)
    assert "Asha" not in payload and "98450" not in payload and row.payload["patient_ref"].startswith("p_")


async def test_duplicate_rejected(client, patient):
    r = await client.post("/v1/patients", json=NEW, headers=auth("receptionist"))
    assert r.status_code == 409 and r.json()["error"]["code"] == "DUPLICATE_PATIENT"
    assert r.json()["error"]["details"]["existing_patient_id"] == patient["id"]


async def test_patient_reads_own_record_only(client, patient, state):
    own = await client.get(f"/v1/patients/{patient['id']}", headers=auth("patient", patient_id=patient["id"]))
    assert own.status_code == 200
    other = await client.get(f"/v1/patients/{patient['id']}", headers=auth("patient", patient_id="someone-else"))
    assert other.status_code == 403
    async with state.db.sessionmaker() as s:
        denied = (await s.execute(select(AuditRecord).where(AuditRecord.outcome == "denied"))).scalars().all()
    assert denied, "refused access must be audited"


async def test_minimal_view_for_lab(client, patient):
    r = await client.get(f"/v1/patients/{patient['id']}", headers=auth("lab_technician"))
    assert r.status_code == 200 and "phone" not in r.json() and "email" not in r.json()


async def test_patient_updates_contact_but_not_demographics(client, patient):
    h = auth("patient", patient_id=patient["id"])
    ok = await client.put(f"/v1/patients/{patient['id']}", json={"city": "Bengaluru"}, headers=h)
    assert ok.status_code == 200 and ok.json()["city"] == "Bengaluru"
    bad = await client.put(f"/v1/patients/{patient['id']}", json={"date_of_birth": "1980-01-01"}, headers=h)
    assert bad.status_code == 403


async def test_search_by_name_and_mrn(client, patient):
    r = await client.get("/v1/patients", params={"q": "verm"}, headers=auth("receptionist"))
    assert r.json()["total"] >= 1 and r.json()["items"][0]["phone_masked"].endswith("1111")
    r = await client.get("/v1/patients", params={"q": patient["mrn"]}, headers=auth("doctor"))
    assert r.json()["items"][0]["id"] == patient["id"]
    assert (await client.get("/v1/patients", headers=auth("patient", patient_id="x"))).status_code == 403


async def test_contact_endpoint_is_service_only(client, patient):
    assert (await client.get(f"/v1/patients/{patient['id']}/contact", headers=auth("admin"))).status_code == 403
    r = await client.get(f"/v1/patients/{patient['id']}/contact", headers=auth("service"))
    assert r.status_code == 200 and r.json()["communications_consent"] is True


class _IdentityOK:
    calls = []

    def __init__(self, *a, **k): ...

    async def post(self, path, **kw):
        _IdentityOK.calls.append((path, kw["json"]["patient_id"]))
        return {"id": "u1"}


class _IdentityDown(_IdentityOK):
    async def post(self, path, **kw):
        raise DependencyUnavailable("identity-service unavailable")


async def test_self_register_creates_account(client, monkeypatch):
    monkeypatch.setattr(api, "ServiceClient", _IdentityOK)
    body = {**NEW, "first_name": "Ravi", "phone": "+91 90000 22222", "username": "ravi.k",
            "password": "Correct-Horse-1"}
    r = await client.post("/v1/patients/self-register", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["has_portal_account"] and _IdentityOK.calls[-1][1] == r.json()["id"]


async def test_self_register_rolls_back_when_identity_down(client, monkeypatch, state):
    monkeypatch.setattr(api, "ServiceClient", _IdentityDown)
    body = {**NEW, "first_name": "Meena", "phone": "+91 90000 33333", "username": "meena.k",
            "password": "Correct-Horse-1"}
    r = await client.post("/v1/patients/self-register", json=body)
    assert r.status_code == 503
    async with state.db.engine.connect() as conn:
        n = (await conn.execute(text("SELECT count(*) FROM patients WHERE first_name='Meena'"))).scalar()
    assert n == 0


async def test_validation_error_format(client):
    r = await client.post("/v1/patients", json={**NEW, "phone": "abc"}, headers=auth("receptionist"))
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert "abc" not in r.text  # submitted values are never echoed


async def test_outbox_relay_routes_to_subscribers(state):
    sent = await state.relay.relay_once()
    assert sent >= 1
    stats = {(r["subscriber"], r["topic"]): r["active"] for r in await state.broker.stats()}
    assert stats.get(("emr-service", "patient-events"), 0) >= 1
    assert stats.get(("billing-service", "patient-events"), 0) >= 1
