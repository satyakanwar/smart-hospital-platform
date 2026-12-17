# CityCare Smart Hospital Platform

An enterprise-style hospital platform for the fictional **CityCare Multi-Specialty Hospital**: ten FastAPI
microservices, an API gateway, event-driven integration, seven AI agents coordinated by a LangGraph
orchestrator (MCP tools, A2A, RAG, human approval), React portals for every role, and Azure infrastructure
as code with monitoring and CI/CD.

> **Synthetic data only.** Every patient, doctor and record is generated. The AI never diagnoses, prescribes
> or makes a final clinical decision; anything with clinical or financial effect waits for a human.

## What is in the box

| Area | Where | Notes |
|---|---|---|
| 10 microservices | `services/*` | Identity, Patient, Doctor & Staff, Appointment, EMR, Laboratory, Pharmacy & Inventory, Billing & Insurance, Bed & Ward, Notification. Database per service, Alembic migrations, health/readiness, tests. |
| Shared library | `common/sh_common` | Auth (RS256 JWT, RBAC, patient scope), audit, outbox, idempotent consumer, broker abstraction (local PostgreSQL broker or Azure Service Bus), telemetry, error model, PII redaction. |
| Events | `events/` | 27 versioned JSON Schemas, topology (10 topics, 22 subscriptions), generated catalogue. Consumers validate every event and dead-letter invalid ones. |
| Gateway | `gateway/` | Local stand-in for Azure API Management (same policies: JWT, rate limit, size limit, correlation ID). |
| AI | `agents/` | 7 agents behind A2A, LangGraph orchestrator with guardrails and approvals, 7 MCP tool servers, RAG over `data/knowledge`, evaluation harness. |
| Portals | `frontend/` | React + TypeScript: patient, doctor, nurse/reception/lab/pharmacy/billing, and admin portals with the assistant built in. |
| Azure | `infra/` | Bicep for every resource (Container Apps, APIM, PostgreSQL Flexible Server, Service Bus, Key Vault, OpenAI, AI Search, Storage, Monitor), scripts, APIM policy. |
| Monitoring | `monitoring/` | 6 Azure Workbooks + KQL pack, 6 Grafana dashboards for local use, alert rules in Bicep. |
| Operations | `docs/operations` | SLOs, runbooks (RB-01…RB-11), error catalogue. |
| CI/CD | `.github/workflows` | `ci` (tests, eval, image build + scan, Compose integration), `deploy` (OIDC, ACR build, migrations, smoke, rollback), `infra` (what-if), `nightly` (load + drills). |

## Run it locally

### Option A — Docker Desktop (recommended)

```powershell
python scripts/gen_local_secrets.py --out .env        # random local secrets (never commit .env)
docker compose up -d --build --wait
python data/synthetic/generate.py
python data/synthetic/seed.py --admin-password <ADMIN_PASSWORD from .env>
```

| Open | URL |
|---|---|
| Portals | http://localhost:8080 |
| API gateway | http://localhost:8000 |
| Traces (Jaeger) | http://localhost:16686 |
| Dashboards (Grafana) | http://localhost:3000 |

Demo sign-ins (for example `patient1`, `dr.dewan.derm0`, `nurse1`, `receptionist1`, `lab1`, `pharmacist1`,
`billing1`) and their passwords are written to `.run/demo-users.json` by the seed script. The `admin` password
is the generated `ADMIN_PASSWORD`. The seed script needs `pip install httpx faker` on the host.

To use the Azure Service Bus emulator instead of the local PostgreSQL broker:
`docker compose -f docker-compose.yml -f docker-compose.servicebus.yml up -d`.

### Option B — without Docker

Needs Python 3.11+ (3.13 tested), Node 20+ and PostgreSQL 16 listening on `localhost:5432`.

PostgreSQL on Windows: install PostgreSQL 16 from postgresql.org (set the `postgres` user's password during
setup), then raise `max_connections` to `300` in `postgresql.conf` and restart the service. Twenty processes each
keep a small connection pool, so the default of 100 can run out. If your `postgres` password is not `postgres`,
tell the runner before `up`:

```powershell
$env:PG_URL = "postgresql+asyncpg://postgres:<your password>@localhost:5432"
```

```powershell
python -m venv .venv; .venv\Scripts\activate
pip install -r requirements-dev.txt
python scripts/dev.py up                  # databases, migrations, 20 processes, secrets in .run/local.env
python data/synthetic/generate.py
python data/synthetic/seed.py --admin-password <ADMIN_PASSWORD from .run/local.env>
cd frontend; npm ci; npm run dev          # http://localhost:5173
```

The runner creates its own databases, all named `citycare_*` (change with `$env:DB_PREFIX`), so it never
touches other databases on the same server. `python scripts/dev.py status` shows every component; `python scripts/dev.py down` stops them. Logs are in
`.run/logs/<component>.log`. For the browser tests, run `python -m playwright install chromium` once. In this mode each
service also serves its OpenAPI documentation at `http://localhost:80xx/docs` (identity 8001 … notification 8010,
orchestrator 8100).

### AI model

By default `LLM_PROVIDER=none`: agents use their deterministic paths (rules, templates and retrieval), so the
platform works with no model and no cost. Set `LLM_PROVIDER=azure` (with `AOAI_ENDPOINT`, managed identity or
`AOAI_API_KEY`) or `LLM_PROVIDER=ollama` to add model-written drafts, routing and the second red-flag screen.

## Tests

| Suite | Command | What it covers |
|---|---|---|
| Unit, API, DB, contract | `cd services/<svc>; python -m pytest` (and `common`, `gateway`) | Business rules, validation, RBAC, migrations, outbox, event contracts |
| Agents | `cd agents; python -m pytest tests` | Guardrails, 7 agents, orchestrator graph, approvals, kill switch |
| Agent evaluation | `python agents/evaluation/run_eval.py` | Golden + hold-out sets with release thresholds |
| End-to-end | `cd tests; python -m pytest e2e` | Case-study scenarios through the gateway |
| Security & privacy | `cd tests; python -m pytest security` | Auth, RBAC, patient isolation, injection, lockout, PII in logs/events, AI security |
| Resilience | `cd tests; python -m pytest resilience` | Service down, malformed events, redrive, duplicates, dependency failure |
| Browser | `cd tests; python -m pytest ui` | Every portal page, booking and assistant (Playwright) |
| Load | `python tests/load/run_load.py --users 20 --duration 60` | Booking journey with p95 and error-rate thresholds |
| Smoke | `python tests/smoke/smoke.py --base-url <gateway or APIM>` | Post-deploy check |

Latest results: [`docs/testing/test_report.md`](docs/testing/test_report.md).

## Deploy to Azure

See [`docs/deployment.md`](docs/deployment.md). In short: create a resource group, set the GitHub variables and
secrets listed there, and run the `deploy` workflow (or `infra/scripts/deploy.sh` from a workstation with the
Azure CLI). **This repository has not been deployed to Azure as part of its development**; the Bicep compiles
and the scripts are syntax-checked, but no Azure resources were created.

## Documentation

- [Architecture and design](docs/architecture/design.md) and [decision records](docs/adr)
- [Event catalogue](events/CATALOG.md)
- [Deploy on an Azure VM (Docker Compose, Prometheus + Grafana)](docs/vm-deployment.md) · [Deployment](docs/deployment.md) · [SLOs](docs/operations/slo.md) · [Runbooks](docs/operations/runbook.md) · [Error catalogue](docs/operations/error_catalogue.md)
- [Agent evaluation](agents/evaluation/README.md) · [Test report](docs/testing/test_report.md)
- [Implementation status by phase](docs/phases/status.md)
