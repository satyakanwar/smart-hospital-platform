"""Privacy checks (case study 6.1 and 7.12, test T9): personal data of the seeded synthetic patients must not
appear in service logs or in event payloads on the broker. Values come from the synthetic dataset itself."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PATIENTS = ROOT / "data" / "synthetic" / "output" / "patients.json"
BROKER_DSN = os.environ.get("BROKER_DSN", "postgresql://postgres:postgres@localhost:5432/"
                                                f"{os.environ.get('DB_PREFIX', 'citycare_')}broker_db")


def _identifiers() -> dict[str, str]:
    if not PATIENTS.exists():
        pytest.skip("synthetic dataset not generated")
    out = {}
    for p in json.loads(PATIENTS.read_text()):
        out[f"{p['first_name']} {p['last_name']}"] = "full name"
        out[p["phone"]] = "phone"
        out[p["phone"].replace(" ", "")[-10:]] = "phone digits"
        out[p.get("email")] = "email"
        out[p.get("insurance_number")] = "insurance number"
    return {k: v for k, v in out.items() if k}


def _log_text() -> str:
    if os.environ.get("COMPOSE") == "1":
        return subprocess.run(["docker", "compose", "logs", "--no-color"], cwd=ROOT, capture_output=True,
                              text=True).stdout
    logs = sorted((ROOT / ".run" / "logs").glob("*.log"))
    if not logs:
        pytest.skip("no local logs")
    return "\n".join(p.read_text(errors="replace") for p in logs)


def test_no_patient_identifiers_in_logs():
    text = _log_text()
    found = sorted({kind for value, kind in _identifiers().items() if value in text})
    assert not found, f"personal data found in logs: {found}"


def test_no_patient_identifiers_in_event_payloads():
    import psycopg2

    try:
        conn = psycopg2.connect(BROKER_DSN)
    except psycopg2.OperationalError:
        pytest.skip("broker database not reachable")
    with conn, conn.cursor() as cur:
        cur.execute("SELECT body FROM broker_messages")
        bodies = "\n".join(r[0] for r in cur.fetchall())
    conn.close()
    assert bodies, "broker has messages to inspect"
    found = sorted({kind for value, kind in _identifiers().items() if value in bodies})
    assert not found, f"personal data found in events: {found}"


def test_events_carry_pseudonymous_patient_ref_only():
    import psycopg2

    try:
        conn = psycopg2.connect(BROKER_DSN)
    except psycopg2.OperationalError:
        pytest.skip("broker database not reachable")
    with conn, conn.cursor() as cur:
        cur.execute("SELECT body FROM broker_messages WHERE state = 'completed' ORDER BY seq DESC LIMIT 500")
        rows = [json.loads(r[0]) for r in cur.fetchall()]
    conn.close()
    forbidden = {"first_name", "last_name", "phone", "email", "address", "date_of_birth", "insurance_number"}
    for env in rows:
        assert not forbidden & set(env.get("data", {})), env["event_type"]
        ref = env.get("patient_ref")
        assert ref is None or (ref.startswith("p_") and len(ref) == 14)
