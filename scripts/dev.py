"""Run the whole platform locally WITHOUT Docker (useful when Docker Desktop is unavailable).

Needs Python 3.11+ with the dev requirements installed and a local PostgreSQL 16.
    python scripts/dev.py up        create databases, run migrations, start every service
    python scripts/dev.py status    health of every service
    python scripts/dev.py down      stop everything started by `up`
    python scripts/dev.py stop <name> / start <name>   (used by the failure drills)
Local secrets are generated once into .run/local.env (git-ignored).
"""
from __future__ import annotations

import json
import os
import secrets
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / ".run"
PG = os.environ.get("PG_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432")
# Prefix for every database this runner creates, so it never reuses databases of other projects on the same
# PostgreSQL server (for example an existing "agent_db").
DB_PREFIX = os.environ.get("DB_PREFIX", "citycare_")

# name, directory, port, database (None = no database), extra env
SERVICES = [
    ("identity", "services/identity", 8001, "identity_db", {}),
    ("patient", "services/patient", 8002, "patient_db", {}),
    ("staff", "services/doctor_staff", 8003, "staff_db", {}),
    ("appointment", "services/appointment", 8004, "appointment_db", {}),
    ("emr", "services/emr", 8005, "emr_db", {}),
    ("lab", "services/lab", 8006, "lab_db", {"CRITICAL_WATCH_INTERVAL_S": "5"}),
    ("pharmacy", "services/pharmacy", 8007, "pharmacy_db", {}),
    ("billing", "services/billing", 8008, "billing_db", {"INVOICE_DIR": str(RUN / "invoices")}),
    ("bed", "services/bed_ward", 8009, "bed_db", {}),
    ("notification", "services/notification", 8010, "notification_db", {"DISPATCH_INTERVAL_S": "1"}),
    ("gateway", "gateway", 8000, None, {"MESSAGING_BACKEND": "none"}),
]
AGENTS = [
    ("mcp-tools", "agents/mcp_servers", 8090, None, {"MESSAGING_BACKEND": "none"}),
    ("orchestrator", "agents/orchestrator", 8100, "agent_db", {}),
] + [(f"agent-{n}", "agents/agent_host", 8101 + i, None, {"AGENT_NAME": n, "MESSAGING_BACKEND": "none"})
     for i, n in enumerate(["concierge", "triage", "clinical_docs", "lab_results", "pharmacy_safety",
                            "billing_insurance", "operations"])]
SERVICE_NAMES = {"identity": "identity-service", "patient": "patient-service", "staff": "staff-service",
                 "appointment": "appointment-service", "emr": "emr-service", "lab": "lab-service",
                 "pharmacy": "pharmacy-service", "billing": "billing-service", "bed": "bed-service",
                 "notification": "notification-service", "gateway": "api-gateway"}


def all_components() -> list[tuple]:
    return SERVICES + [a for a in AGENTS if (ROOT / a[1]).exists()]


def local_secrets() -> dict[str, str]:
    RUN.mkdir(exist_ok=True)
    path = RUN / "local.env"
    if not path.exists():
        clients = ["notification-service", "pharmacy-service", "billing-service", "patient-service",
                   "agent-platform"]
        vals = {f"SECRET_{c.split('-')[0].upper()}": secrets.token_urlsafe(24) for c in clients}
        vals["PATIENT_REF_HMAC_KEY"] = secrets.token_urlsafe(32)
        vals["ADMIN_PASSWORD"] = "Admin-" + secrets.token_urlsafe(10)
        path.write_text("\n".join(f"{k}={v}" for k, v in vals.items()) + "\n")
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)


def env_for(name: str, db: str | None, extra: dict) -> dict:
    s = local_secrets()
    urls = {f"{n.upper().replace('-', '_')}_URL": f"http://localhost:{p}" for n, _, p, _, _ in all_components()}
    env = {**os.environ, **urls,
           "ENVIRONMENT": "local", "LOG_LEVEL": "INFO", "TOPOLOGY_FILE": str(ROOT / "events" / "topology.yaml"),
           "BROKER_DATABASE_URL": f"{PG}/{DB_PREFIX}broker_db", "MESSAGING_BACKEND": "pg",
           "JWT_JWKS_URL": "http://localhost:8001/.well-known/jwks.json", "IDENTITY_URL": "http://localhost:8001",
           "ORCHESTRATOR_URL": "http://localhost:8100", "MCP_TOOLS_URL": "http://localhost:8090",
           "PATIENT_REF_HMAC_KEY": s["PATIENT_REF_HMAC_KEY"], "PYTHONPATH": str(ROOT / "agents"),
           "LLM_PROVIDER": os.environ.get("LLM_PROVIDER", "none")}
    svc = SERVICE_NAMES.get(name, name)
    client_key = f"SECRET_{svc.split('-')[0].upper()}"
    if client_key in s:
        env["SERVICE_CLIENT_ID"], env["SERVICE_CLIENT_SECRET"] = svc, s[client_key]
    if name == "orchestrator":
        env["SERVICE_CLIENT_ID"], env["SERVICE_CLIENT_SECRET"] = "agent-platform", s["SECRET_AGENT"]
    if name == "identity":
        clients = ["notification-service", "pharmacy-service", "billing-service", "patient-service", "agent-platform"]
        env["SERVICE_CLIENTS"] = ";".join(f"{c}={s['SECRET_' + c.split('-')[0].upper()]}" for c in clients)
        env["BOOTSTRAP_ADMIN_USERNAME"], env["BOOTSTRAP_ADMIN_PASSWORD"] = "admin", s["ADMIN_PASSWORD"]
    if db:
        env["DATABASE_URL"] = f"{PG}/{DB_PREFIX}{db}"
    env.update(extra)
    return env


def create_databases() -> None:
    import psycopg2

    admin = PG.replace("+asyncpg", "") + "/postgres"
    conn = psycopg2.connect(admin)
    conn.autocommit = True
    with conn.cursor() as cur:
        for db in {DB_PREFIX + c[3] for c in all_components() if c[3]} | {f"{DB_PREFIX}broker_db"}:
            cur.execute("SELECT 1 FROM pg_database WHERE datname=%s", (db,))
            if not cur.fetchone():
                cur.execute(f'CREATE DATABASE "{db}"')
    conn.close()


def migrate() -> None:
    for name, d, _, db, extra in all_components():
        if db and (ROOT / d / "alembic.ini").exists():
            r = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT / d,
                               env={**env_for(name, db, extra),
                                    "PYTHONPATH": os.pathsep.join([str(ROOT / d), str(ROOT / "agents")])},
                               capture_output=True, text=True)
            if r.returncode != 0:  # show alembic's own error instead of a bare exit code
                sys.exit(f"migration failed for {name}:\n{(r.stderr or r.stdout)[-3000:]}")
            print(f"migrated {name}")


def start(name: str) -> None:
    comp = next(c for c in all_components() if c[0] == name)
    _, d, port, db, extra = comp
    (RUN / "logs").mkdir(parents=True, exist_ok=True)
    log = open(RUN / "logs" / f"{name}.log", "ab")
    env = env_for(name, db, extra)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / d), str(ROOT / "agents")])
    # Own process group, so `stop` ends the service and anything it started (POSIX session / Windows group).
    group = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
             else {"start_new_session": True})
    # Windows: psycopg (LangGraph checkpoints) cannot run on the default Proactor event loop; use the selector loop.
    loop = ["--loop", "asyncio:SelectorEventLoop"] if os.name == "nt" else []
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port",
                             str(port), "--no-access-log", *loop], cwd=ROOT / d, env=env, stdout=log, stderr=log,
                            **group)
    pids = _pids()
    pids[name] = proc.pid
    (RUN / "pids.json").write_text(json.dumps(pids))


def stop(name: str) -> None:
    pids = _pids()
    pid = pids.pop(name, None)
    if pid:
        if os.name == "nt":  # Windows has no killpg; end the process tree
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        else:
            try:
                os.killpg(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
    (RUN / "pids.json").write_text(json.dumps(pids))


def _answers(port: int) -> bool:
    """True if something already serves on the port (a component from an earlier `up`). After a reboot the
    old pids.json entries are stale, so the port, not the pid file, decides whether to start a component."""
    try:
        httpx.get(f"http://127.0.0.1:{port}/health", timeout=1)
        return True
    except httpx.HTTPError:
        return False


def _pids() -> dict:
    p = RUN / "pids.json"
    return json.loads(p.read_text()) if p.exists() else {}


def status(wait: float = 0) -> bool:
    deadline = time.time() + wait
    while True:
        results = {}
        for name, _, port, _, _ in all_components():
            try:
                results[name] = httpx.get(f"http://127.0.0.1:{port}/ready", timeout=3).status_code == 200
            except httpx.HTTPError:
                results[name] = False
        if all(results.values()) or time.time() >= deadline:
            for k, v in results.items():
                print(f"  {k:<14} {'ready' if v else 'DOWN'}")
            return all(results.values())
        time.sleep(1)


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "up":
        local_secrets()
        create_databases()
        migrate()
        if not _answers(8001):
            start("identity")
            time.sleep(3)  # other services fetch the identity JWKS
        for name, _, port, _, _ in all_components():
            if name != "identity" and not _answers(port):
                start(name)
        ok = status(wait=60)
        print("platform ready" if ok else "some components are not ready; see .run/logs/")
        print(f"admin password: see {RUN / 'local.env'} (ADMIN_PASSWORD)")
    elif cmd == "down":
        for name in list(_pids()):
            stop(name)
        print("stopped")
    elif cmd == "stop":
        stop(sys.argv[2])
    elif cmd == "start":
        start(sys.argv[2])
    elif cmd == "migrate":
        create_databases()
        migrate()
    else:
        sys.exit(0 if status() else 1)


if __name__ == "__main__":
    main()
