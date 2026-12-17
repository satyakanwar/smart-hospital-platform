import pytest
from sqlalchemy import select

from sh_common.models import OutboxMessage
from sh_common.testing import auth

NURSE = auth("nurse", sub="u-nurse")


@pytest.fixture(scope="module")
async def ward(client):
    w = await client.post("/v1/wards", headers=auth("admin"), json={"code": "GW1", "name": "General Ward 1",
                                                                    "ward_type": "general"})
    assert w.status_code == 201
    r = await client.post(f"/v1/wards/{w.json()['id']}/beds", headers=auth("admin"), json={"labels": ["A1", "A2", "A3"]})
    return r.json()


async def test_one_patient_per_bed_and_bed_per_patient(client, ward):
    a1, a2 = ward["beds"][0]["id"], ward["beds"][1]["id"]
    r = await client.post("/v1/admissions", headers=NURSE, json={"patient_id": "p1", "bed_id": a1})
    assert r.status_code == 201
    taken = await client.post("/v1/admissions", headers=NURSE, json={"patient_id": "p2", "bed_id": a1})
    assert taken.status_code == 409 and taken.json()["error"]["code"] == "BED_UNAVAILABLE"
    twice = await client.post("/v1/admissions", headers=NURSE, json={"patient_id": "p1", "bed_id": a2})
    assert twice.status_code == 409
    occ = (await client.get("/v1/occupancy", headers=auth("admin"))).json()
    assert occ["occupied"] == 1 and occ["wards"][0]["occupancy_ratio"] == round(1 / 3, 3)


async def test_transfer_and_discharge_publish_events(client, ward, state):
    adm = (await client.get("/v1/admissions", params={"patient_id": "p1"}, headers=NURSE)).json()[0]
    t = await client.post(f"/v1/admissions/{adm['id']}/transfer", headers=NURSE,
                          json={"to_bed_id": ward["beds"][2]["id"]})
    assert t.status_code == 200 and t.json()["bed_id"] == ward["beds"][2]["id"]
    d = await client.post(f"/v1/admissions/{adm['id']}/discharge", headers=NURSE)
    assert d.json()["status"] == "discharged"
    beds = {b["label"]: b["status"] for b in (await client.get("/v1/beds", headers=NURSE)).json()}
    assert beds["A3"] == "cleaning" and beds["A1"] == "cleaning"
    assert (await client.put(f"/v1/beds/{ward['beds'][2]['id']}/status", headers=NURSE,
                             json={"status": "available"})).json()["status"] == "available"
    async with state.db.sessionmaker() as s:
        types = [r.event_type for r in (await s.execute(select(OutboxMessage))).scalars()]
    assert {"PatientAdmitted", "PatientTransferred", "PatientDischarged"} <= set(types)


async def test_roles(client, ward):
    r = await client.post("/v1/admissions", headers=auth("receptionist"),
                          json={"patient_id": "p9", "bed_id": ward["beds"][1]["id"]})
    assert r.status_code == 403
    assert (await client.get("/v1/occupancy", headers=auth("patient", patient_id="p1"))).status_code == 403
