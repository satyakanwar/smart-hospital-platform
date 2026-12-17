"""Stop/start components and talk to the local broker, for both run modes:
local processes (scripts/dev.py) or Docker Compose (COMPOSE=1)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = os.environ.get("COMPOSE") == "1"
PORTS = {"identity": 8001, "patient": 8002, "staff": 8003, "appointment": 8004, "emr": 8005, "lab": 8006,
         "pharmacy": 8007, "billing": 8008, "bed": 8009, "notification": 8010}
BROKER_DSN = os.environ.get("BROKER_DSN", "postgresql://postgres:postgres@localhost:5432/"
                                                f"{os.environ.get('DB_PREFIX', 'citycare_')}broker_db")


def _health(name: str) -> bool:
    if COMPOSE:
        out = subprocess.run(["docker", "compose", "ps", "--format", "json", name], cwd=ROOT,
                             capture_output=True, text=True).stdout
        return '"Health":"healthy"' in out.replace(" ", "")
    try:
        return httpx.get(f"http://localhost:{PORTS[name]}/ready", timeout=1).status_code == 200
    except httpx.HTTPError:
        return False


def stop(name: str) -> None:
    if COMPOSE:
        subprocess.run(["docker", "compose", "stop", name], cwd=ROOT, check=True, capture_output=True)
    else:
        subprocess.run([sys.executable, str(ROOT / "scripts" / "dev.py"), "stop", name], check=True)
    deadline = time.time() + 20
    while _health(name) and time.time() < deadline:
        time.sleep(0.3)
    assert not _health(name), f"{name} still answering"


def start(name: str) -> None:
    if COMPOSE:
        subprocess.run(["docker", "compose", "start", name], cwd=ROOT, check=True, capture_output=True)
    else:
        subprocess.run([sys.executable, str(ROOT / "scripts" / "dev.py"), "start", name], check=True,
                       capture_output=True)
    deadline = time.time() + 60
    while not _health(name) and time.time() < deadline:
        time.sleep(0.5)
    assert _health(name), f"{name} did not become ready"


def broker_sql(sql: str, params: tuple = ()) -> list[tuple]:
    import psycopg2

    with psycopg2.connect(BROKER_DSN) as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall() if cur.description else []


def inject(subscriber: str, topic: str, event_type: str, body: str | dict, message_id: str | None = None) -> str:
    """Insert a message directly into one subscription (what a faulty producer would do)."""
    mid = message_id or str(uuid.uuid4())
    raw = body if isinstance(body, str) else json.dumps(body)
    broker_sql("INSERT INTO broker_messages (topic, subscriber, message_id, event_type, body) "
               "VALUES (%s, %s, %s, %s, %s)", (topic, subscriber, mid, event_type, raw))
    return mid


def message_state(subscriber: str, message_id: str) -> tuple | None:
    rows = broker_sql("SELECT state, dead_letter_reason, delivery_count FROM broker_messages "
                      "WHERE subscriber=%s AND message_id=%s", (subscriber, message_id))
    return rows[0] if rows else None
