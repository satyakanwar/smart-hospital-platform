# Implementation status by phase

| Phase | Scope | Status | Where |
|---|---|---|---|
| 1 | Repository structure, standards, shared library | Done | `common/`, `templates/`, `scripts/new_service.py` |
| 2 | Identity & Access | Done | `services/identity` |
| 3 | Patient, Doctor & Staff | Done | `services/patient`, `services/doctor_staff` |
| 4 | Appointment (concurrency-safe booking, waitlist) | Done | `services/appointment` |
| 5 | EMR, Laboratory | Done | `services/emr`, `services/lab` |
| 6 | Pharmacy & Inventory, Billing & Insurance | Done | `services/pharmacy`, `services/billing` |
| 7 | Bed & Ward, Notification | Done | `services/bed_ward`, `services/notification` |
| 8 | Event-driven integration (outbox, broker, DLQ, sagas, contracts) | Done | `common/sh_common/messaging`, `events/` |
| 9 | React portals | Done | `frontend/` |
| 10 | Containers and Compose | Written and config-validated; **images not built here** (registry access blocked) | Dockerfiles, `docker-compose*.yml` |
| 11 | Azure IaC, APIM, CI/CD | Written, Bicep compiles; **not deployed** | `infra/`, `.github/workflows` |
| 12 | MCP tools and RAG | Done (local retriever tested; Azure AI Search path not exercised) | `agents/mcp_servers`, `agents/agent_common/rag.py` |
| 13 | Seven agents with A2A | Done (deterministic paths tested; model paths not exercised) | `agents/*` |
| 14 | LangGraph orchestrator, approvals, memory, Foundry variant | Done; Foundry-hosted variant is configuration-only and untested | `agents/orchestrator` |
| 15 | Observability: telemetry, 6 dashboards, alerts, SLOs, runbooks | Done locally; Azure workbooks and alerts written, not deployed | `monitoring/`, `infra/bicep/modules/alerts.bicep`, `docs/operations` |
| 16 | Agent evaluation | Done | `agents/evaluation` |
| 17 | Security, privacy, resilience, load testing | Done | `tests/security`, `tests/resilience`, `tests/load` |
| 18 | Documentation and hand-over | Done | `README.md`, `docs/` |

## Known gaps and next steps

1. Run the deploy workflow against a dev subscription; fix first-run issues; record results here.
2. Build images in CI and review Trivy findings.
3. Configure Azure OpenAI or Ollama and re-run `agents/evaluation/run_eval.py` to measure the model paths,
   including the model red-flag screen; add an LLM-as-judge set for summary faithfulness.
4. Replace the built-in identity with Entra ID / External ID if the hospital requires it (ADR 004).
5. Add network isolation (private endpoints, VNet) before any non-synthetic data.
