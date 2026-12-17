"""Load the synthetic data set into a running platform through the API gateway (never into databases directly).

Usage: python data/synthetic/seed.py --gateway http://localhost:8000 --admin-password <from .run/local.env>
Writes the synthetic demo logins to .run/demo-users.json. All demo users share one password: DEMO_PASSWORD from
the environment, else the one from a previous seed run, else a newly generated random one.
"""
from __future__ import annotations

import argparse
import json
from datetime import date, time, timedelta
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(__file__).parent / "output"
def _demo_password() -> str:
    import os
    import secrets

    if os.environ.get("DEMO_PASSWORD"):
        return os.environ["DEMO_PASSWORD"]
    previous = Path(__file__).resolve().parents[2] / ".run" / "demo-users.json"
    if previous.exists():  # re-seeding must keep working logins
        users = json.loads(previous.read_text())
        pw = next((u["password"] for u in users.values() if u.get("role") != "admin"), None)
        if pw:
            return pw
    return "Demo-" + secrets.token_urlsafe(12)


DEMO_PASSWORD = _demo_password()


class Api:
    def __init__(self, base: str) -> None:
        self.c = httpx.Client(base_url=base.rstrip("/") + "/api", timeout=30)
        self.token: str | None = None

    def login(self, username: str, password: str) -> dict:
        r = self.c.post("/identity/v1/auth/login", json={"username": username, "password": password})
        r.raise_for_status()
        self.token = r.json()["access_token"]
        return r.json()

    def call(self, method: str, path: str, ok=(200, 201), **kw):
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        r = self.c.request(method, path, headers=headers, **kw)
        if r.status_code not in ok:
            raise RuntimeError(f"{method} {path} -> {r.status_code}: {r.text[:300]}")
        return r.json() if r.content else None


def load(name: str):
    return json.loads((DATA / f"{name}.json").read_text())


def main(gateway: str, admin_password: str, slot_days: int) -> None:
    api = Api(gateway)
    api.login("admin", admin_password)
    users = {"admin": {"role": "admin", "password": admin_password}}

    existing = {d["code"]: d for d in api.call("GET", "/staff/v1/departments")}
    for d in load("departments"):
        if d["code"] not in existing:
            existing[d["code"]] = api.call("POST", "/staff/v1/departments", json=d)
    print(f"departments: {len(existing)}")

    def user(username, role, display, staff_id=None):
        r = api.c.post("/identity/v1/users", headers={"Authorization": f"Bearer {api.token}"}, json={
            "username": username, "password": DEMO_PASSWORD, "role": role, "display_name": display,
            "staff_id": staff_id})
        if r.status_code not in (201, 409):
            raise RuntimeError(r.text)
        users[username] = {"role": role, "password": DEMO_PASSWORD, "staff_id": staff_id}

    known_doctors = {f"{d['first_name']} {d['last_name']}": d for d in api.call("GET", "/staff/v1/doctors")}
    weekdays = [{"weekday": wd, "start_time": time(9).isoformat(), "end_time": time(13).isoformat(),
                 "slot_minutes": 15} for wd in range(6)] + [
               {"weekday": wd, "start_time": time(14).isoformat(), "end_time": time(17).isoformat(),
                "slot_minutes": 15} for wd in range(5)]
    for doc in load("doctors"):
        name = f"{doc['first_name']} {doc['last_name']}"
        rec = known_doctors.get(name) or api.call("POST", "/staff/v1/staff", json={
            "kind": "doctor", "first_name": doc["first_name"], "last_name": doc["last_name"],
            "department_id": existing[doc["department_code"]]["id"], "specialty": doc["specialty"],
            "qualification": doc["qualification"], "consultation_fee": doc["consultation_fee"]})
        api.call("PUT", f"/staff/v1/doctors/{rec['id']}/schedule", json=weekdays)
        user(doc["key"], "doctor", f"Dr {name}", rec["id"])
    created = api.call("POST", "/staff/v1/slots/generate", json={"from_date": date.today().isoformat(),
                                                                 "days": slot_days})
    print(f"doctors: {len(load('doctors'))}, slots created: {created['created']}")
    for s in load("staff"):
        rec = api.call("POST", "/staff/v1/staff", json={"kind": s["role"], "first_name": s["first_name"],
                                                        "last_name": s["last_name"]})
        user(s["username"], s["role"], f"{s['first_name']} {s['last_name']}", rec["id"])
    user("sre1", "sre", "Site Reliability Engineer")

    for t in load("lab_tests"):
        api.call("PUT", f"/lab/v1/tests/{t['code']}", json=t)
    for t in load("tariffs"):
        api.call("PUT", f"/billing/v1/tariffs/{t['code']}", json=t)
    for d in load("drugs"):
        api.call("PUT", f"/pharmacy/v1/drugs/{d['code']}", json=d)
    for i in load("interactions"):
        api.call("POST", "/pharmacy/v1/interactions", ok=(201, 409), json=i)
    print("lab catalogue, tariffs, formulary and interactions loaded")

    wards = {w["code"]: w for w in api.call("GET", "/bed/v1/wards")}
    for w in load("wards"):
        if w["code"] not in wards:
            rec = api.call("POST", "/bed/v1/wards", json={k: w[k] for k in ("code", "name", "ward_type", "floor")})
            api.call("POST", f"/bed/v1/wards/{rec['id']}/beds",
                     json={"labels": [f"{w['code']}-{i + 1:02d}" for i in range(w["beds"])]})
    print("wards and beds created")

    # Stock is received by a pharmacist; patients are registered by reception.
    ph = Api(gateway)
    ph.login("pharmacist1", DEMO_PASSWORD)
    for d in load("drugs"):
        ph.call("POST", "/pharmacy/v1/stock/receive", json={
            "drug_code": d["code"], "batch_no": f"SYN-{d['code']}-01", "quantity": d["reorder_level"] * 4,
            "expiry_date": (date.today() + timedelta(days=365)).isoformat()})
    rec = Api(gateway)
    rec.login("receptionist1", DEMO_PASSWORD)
    nurse = Api(gateway)
    nurse.login("nurse1", DEMO_PASSWORD)
    doctor = Api(gateway)
    doctor.login(load("doctors")[0]["key"], DEMO_PASSWORD)
    n = 0
    patients = load("patients")
    for p in patients:
        body = {k: v for k, v in p.items() if k not in ("portal_username", "allergies") and v is not None}
        body["consents"] = [{"consent_type": t, "granted": True} for t in
                            ("treatment", "data_processing", "communications", "ai_assistance")]
        r = rec.c.post("/patient/v1/patients", json=body, headers={"Authorization": f"Bearer {rec.token}"})
        if r.status_code == 409:
            continue
        r.raise_for_status()
        pid = r.json()["id"]
        n += 1
        if p["portal_username"]:
            rec.call("POST", f"/patient/v1/patients/{pid}/portal-account", ok=(201, 409),
                     json={"username": p["portal_username"], "password": DEMO_PASSWORD})
            users[p["portal_username"]] = {"role": "patient", "password": DEMO_PASSWORD, "patient_id": pid}
        p["id"] = pid
    print(f"patients registered: {n}")
    # Allergies are clinical data recorded in the EMR once the chart exists (after PatientRegistered).
    import time as _t

    _t.sleep(3)
    for p in patients:
        for a in p.get("allergies", []):
            if p.get("id"):
                doctor.call("POST", f"/emr/v1/patients/{p['id']}/allergies", ok=(201, 404),
                            json={"substance": a, "severity": "moderate"})
    (ROOT / ".run").mkdir(exist_ok=True)
    (ROOT / ".run" / "demo-users.json").write_text(json.dumps(users, indent=2))
    print(f"{len(users)} demo logins written to .run/demo-users.json")


def _admin_password() -> str:
    import os

    if os.environ.get("ADMIN_PASSWORD"):
        return os.environ["ADMIN_PASSWORD"]
    for f in (ROOT / ".run" / "local.env", ROOT / ".env"):
        if f.exists():
            for line in f.read_text(encoding="utf-8-sig").splitlines():
                if line.strip().startswith("ADMIN_PASSWORD="):
                    return line.split("=", 1)[1].strip()
    raise SystemExit("Admin password not found: start the platform first (python scripts/dev.py up) "
                     "or pass --admin-password")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--gateway", default="http://localhost:8000")
    ap.add_argument("--admin-password", help="default: ADMIN_PASSWORD from the environment, .run/local.env "
                                             "(scripts/dev.py) or .env (Docker Compose)")
    ap.add_argument("--slot-days", type=int, default=14)
    a = ap.parse_args()
    main(a.gateway, a.admin_password or _admin_password(), a.slot_days)
