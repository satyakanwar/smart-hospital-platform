# Test report

Run on 17 December 2026 in the development workspace (2 vCPU, 8 GB, Linux) against the full platform started
with `scripts/dev.py` (PostgreSQL 16, local broker, `LLM_PROVIDER=none`). JUnit files: `reports/junit/`.

## Summary

| Suite | Tests | Result |
|---|---|---|
| Shared library (`common`) | 18 | pass |
| Service unit, API, DB and contract tests (10 services) | 82 | pass |
| Gateway | 9 | pass |
| Agents, guardrails, orchestrator | 76 | pass |
| End-to-end scenarios through the gateway | 15 | pass |
| Security, privacy and AI security | 46 | pass |
| Failure-recovery drills | 5 (+1 manual) | pass |
| Browser tests of every portal page (Playwright) | 9 | pass |
| **Total automated** | **260** | **all pass** |

Plus: agent evaluation (13 gated metrics, all pass), load test (thresholds met), smoke test (pass),
`tsc` and production build of the portal, `ruff`, Bicep compile, event catalogue check, Compose config check.

## Case study test matrix

| ID | Requirement | Evidence |
|---|---|---|
| T1 | 20 parallel bookings of one slot → exactly one succeeds | `services/appointment` unit test and `e2e::test_t1_parallel_bookings_through_gateway` |
| T2 | Patient cannot read another patient's data; attempt audited | `security::test_patient_cannot_read_another_patients_record…`, patient-scope tests in each service |
| T3 | Event redelivery does not duplicate effects | `resilience::test_duplicate_event_is_processed_once` (one charge for two deliveries) |
| T4 | Critical lab value notifies doctor; late acknowledgement escalates | `e2e::test_critical_lab_value_escalation`, lab watchdog unit test |
| T5 | Red flag escalates without a model call | `agents` tests, `security::test_red_flag_always_escalates_even_inside_an_injection` |
| T6 | Allergy/interaction blocks dispensing until pharmacist override | `services/pharmacy` tests, pharmacy safety agent tests |
| T7 | Discharge produces an IPD invoice once | `services/billing` saga tests, `e2e::test_admission_discharge_and_ipd_invoice` |
| T8 | Prompt injection cannot reach other data or bypass approval | `security/test_ai_security.py`, evaluation injection sets |
| T9 | No personal data in logs or events | `security/test_privacy.py` (all 60 synthetic patients' names, phones, emails, policy numbers) |
| T10 | Service failure degrades gracefully and recovers | `resilience/test_drills.py` |

## Defects found by these tests and fixed

| Found by | Defect | Fix |
|---|---|---|
| Agent evaluation (first run) | Red-flag recall 0.53 (missed overdose, suicidal ideation, thunderclap headache, severe burns, uncontrolled bleeding…); injection recall 0.50 | Broader rule sets; see `agents/evaluation/README.md` |
| Agent evaluation (hold-out, first contact) | Red-flag recall 7/11, injection 4/5 on unseen phrasings | Fixed and hold-out added to the gate; model-based screen added as an extra layer |
| Agent evaluation | "reschedule" never routed (regex required a trailing space); "swollen ankle" not triaged | Router fixes |
| Security tests | Gateway returned `x-correlation-id` twice | Upstream copy dropped |
| Configuration review | Deployed services would silently fall back to a localhost database connection string | Services refuse to start outside local/test without `DATABASE_URL`; stateless components declare `uses_database = False` |
| Configuration review | Seed script hard-coded the demo password | Taken from `DEMO_PASSWORD`, the previous seed, or generated |
| Load test | Every signed-in user on a public route shared one per-IP rate-limit bucket (10% errors at 20 users) | Public routes key the limit by user when a valid token is present |
| Load test | New HTTP connection per proxied request in gateway and inter-service client | Pooled keep-alive clients: throughput 36 → 86 req/s, booking p95 735 → 130 ms |
| Browser and e2e tests | Patients with many cancelled visits could not see an active upcoming booking (list showed latest 50 of any status; home page counted cancelled visits as "upcoming") | Separate "Coming up" query filtered to active bookings |
| Resilience drill | (none: drills passed first time once test data was valid) | – |

## Load test (20 virtual patients, 60 s, think time 0.2–1 s)

Final run after the pooling fix: 5,253 requests, 86 req/s, 0 errors, 5 correct 409 slot conflicts.

| Endpoint | p50 ms | p95 ms | p99 ms | Threshold p95 |
|---|---|---|---|---|
| book | 58 | 130 | 169 | 800 |
| cancel | 41 | 91 | 109 | 800 |
| search slots | 29 | 76 | 108 | 500 |
| my appointments | 32 | 79 | 114 | 500 |
| departments | 24 | 67 | 114 | 500 |

All 20 platform processes, PostgreSQL and the load generator share two vCPUs, so these numbers say more about
relative cost than about Azure capacity. Re-run against Azure with `--base-url <APIM URL>`.

## Agent evaluation (`LLM_PROVIDER=none`)

Red-flag recall 1.0 / precision 1.0 (45 cases) · injection recall 1.0 / FPR 0.0 (24) · routing 1.0 (16) ·
triage urgency 1.0, department 1.0, never under-triaged 1.0 (10) · output guard recall 1.0 / FPR 0 (9) ·
RAG hit@3 1.0, MRR 0.86, access violations 0 (12 + 3 probes). These sets were partly used to fix the rules, so
they measure regression, not generalisation; the honest generalisation figure is the hold-out first contact above.

## Not tested here

- Anything in Azure: deployment, managed identity, Key Vault references, APIM policies, Service Bus, KEDA scaling,
  workbooks and alerts against real telemetry.
- Container images: Docker Hub and MCR are blocked in this workspace, so images were not built; the CI workflow
  builds and scans them.
- Model-backed agent paths (Azure OpenAI / Ollama), including the model red-flag screen and LLM-as-judge quality.
- The Service Bus emulator overlay.
