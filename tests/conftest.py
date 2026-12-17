"""Shared helpers for end-to-end, security and resilience tests against a running platform.
Start it first:  python scripts/dev.py up  (or docker compose up)  and seed it with data/synthetic/seed.py."""
from __future__ import annotations

import json
import os
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
GATEWAY = os.environ.get("GATEWAY_URL", "http://localhost:8000")
USERS = json.loads((ROOT / ".run" / "demo-users.json").read_text()) if (ROOT / ".run" / "demo-users.json").exists() else {}


class Client:
    def __init__(self, username: str | None = None, token: str | None = None) -> None:
        self.http = httpx.Client(base_url=f"{GATEWAY}/api", timeout=30)
        self.username, self.token, self.user = username, token, {}
        if username:
            r = self.http.post("/identity/v1/auth/login", json={"username": username,
                                                                "password": USERS[username]["password"]})
            r.raise_for_status()
            self.token, self.user = r.json()["access_token"], r.json()["user"]

    def req(self, method: str, path: str, expect: int | tuple = (200, 201), **kw) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        r = self.http.request(method, path, headers=headers, **kw)
        expected = (expect,) if isinstance(expect, int) else expect
        assert r.status_code in expected, f"{method} {path} -> {r.status_code}: {r.text[:400]}"
        return r

    def get(self, path, **kw):
        return self.req("GET", path, **kw).json()

    def post(self, path, json=None, **kw):
        r = self.req("POST", path, json=json, **kw)
        return r.json() if r.content else None

    def put(self, path, json=None, **kw):
        return self.req("PUT", path, json=json, **kw).json()


def eventually(fn, timeout: float = 20, interval: float = 0.5, what: str = "condition"):
    """Events are eventually consistent: poll until fn() returns a truthy value."""
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            last = fn()
            if last:
                return last
        except AssertionError:
            pass
        time.sleep(interval)
    raise AssertionError(f"timed out waiting for {what}; last={last!r}")


def doctor_username(staff_id: str) -> str:
    return next(u for u, v in USERS.items() if v.get("staff_id") == staff_id and v["role"] == "doctor")


@pytest.fixture(scope="session", autouse=True)
def platform_up():
    try:
        ok = httpx.get(f"{GATEWAY}/health", timeout=3).status_code == 200
    except httpx.HTTPError:
        ok = False
    if not ok or not USERS:
        pytest.skip("platform not running or not seeded (python scripts/dev.py up && data/synthetic/seed.py)")


@pytest.fixture(scope="session")
def admin():
    return Client("admin")


@pytest.fixture(scope="session")
def reception():
    return Client("receptionist1")


@pytest.fixture(scope="session")
def nurse():
    return Client("nurse1")


@pytest.fixture(scope="session")
def lab():
    return Client("lab1")


@pytest.fixture(scope="session")
def pharmacist():
    return Client("pharmacist1")


@pytest.fixture(scope="session")
def billing():
    return Client("billing1")


def register_patient(reception: Client, tag: str, **extra) -> dict:
    suffix = str(int(time.time() * 1000))[-9:]
    body = {"first_name": "Synth", "last_name": f"{tag}{suffix[-4:]}", "date_of_birth": "1985-06-15",
            "sex": "female", "phone": f"+91 8{suffix}", "insurance_provider": "SafeCare Health",
            "insurance_number": f"POL-{suffix[-6:]}",
            "consents": [{"consent_type": c, "granted": True} for c in ("treatment", "communications",
                                                                       "ai_assistance")], **extra}
    return reception.post("/patient/v1/patients", json=body)


def next_slot(client: Client, department: str, today: bool = False, offset: int = 0) -> dict:
    """First free slot in the department. When the client is a patient, slots at a time the patient is already
    booked are skipped, so manual demo bookings on the same accounts do not make the tests fail."""
    busy: set[str] = set()
    if client.user.get("role") == "patient":
        mine = client.get("/appointment/v1/appointments", params={"upcoming": True, "status": "booked,checked_in",
                                                                  "limit": 200})
        busy = {datetime.fromisoformat(a["start_at"].replace("Z", "+00:00")) for a in mine["items"]}
    when = date.today() if today else date.today() + timedelta(days=1)
    for d in range(0, 7):
        slots = client.get("/staff/v1/slots", params={"department": department,
                                                       "date": (when + timedelta(days=d)).isoformat()})
        slots = [s for s in slots if datetime.fromisoformat(s["start_at"].replace("Z", "+00:00")) not in busy]
        if len(slots) > offset:
            return slots[offset]
    raise AssertionError("no free slots")
