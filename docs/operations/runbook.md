# Incident runbooks

Each alert links here by ID. Steps assume Azure; the local equivalent is in brackets.
All commands use synthetic data environments only.

**General first steps for any page**
1. Acknowledge the alert in the action group notification and open the linked dashboard.
2. Take the correlation ID or message ID from the alert or a failing request and search it:
   `AppTraces | where Properties.correlation_id == "<id>"` (locally: `grep <id> .run/logs/*.log`, or Jaeger at :16686).
3. Check what changed: `az containerapp revision list -g <rg> -n <app> -o table` and the latest deploy workflow run.
4. If a release in the last hour is the likely cause, roll back first and investigate after (RB-11).

---

## RB-01 Service errors or unavailable
*Alerts: `service-5xx-rate`, `container-restarts`, `gateway-availability`, `slo-availability-fast-burn`.*

1. Dashboard 1: which service, since when, all replicas or one?
2. `az containerapp logs show -g <rg> -n <app> --type system --tail 50` — look for `OOMKilled`, `BackOff`, failed probes.
   [local: `python scripts/dev.py status`, `.run/logs/<svc>.log`]
3. `/ready` failing but `/health` fine → a dependency (database, broker, identity JWKS). Go to RB-09 or RB-04.
4. Memory exhaustion → raise `memory` in `main.bicep` for that app, or scale out: `az containerapp update --min-replicas 2`.
5. Callers see `DEP_UNAVAILABLE` while the circuit breaker is open; it half-opens after 30 s. Do not restart callers.
6. Recovery check: 5xx rate back under 1% for 15 minutes; alert auto-resolves.

## RB-02 Slow appointment booking
*Alert: `appointment-latency`.*

1. Dashboard 2 "Slowest operations": is it the booking route only, or everything in appointment-service?
2. Dependency view: slow staff-service calls (doctor schedule lookup) or slow PostgreSQL?
3. Many `SLOT_TAKEN` responses mean contention on popular slots — expected at clinic opening; no action.
4. PostgreSQL CPU high → RB-09. Lock waits: `SELECT * FROM pg_stat_activity WHERE wait_event_type = 'Lock'`.
5. Scale: `az containerapp update -g <rg> -n appointment --max-replicas 15`.

## RB-03 Critical lab result not acknowledged (patient safety, severity 0)
*Alert: `critical-lab-unacknowledged`.*

1. **Clinical first.** Phone the ward or duty doctor named in the lab order; the Lab Results Agent is not a substitute.
2. Dashboard 3 "Critical alerts by status": a single result, or all critical results?
3. All results: check notification-service (RB-01) and the `lab-events` → `notification-service` subscription (RB-04).
4. Single result: confirm the ordering doctor is on duty in staff-service; reassign via the lab portal.
5. After the incident, record the timeline; this alert always gets a post-incident review.

## RB-04 Dead-lettered events or Service Bus backlog
*Alerts: `dead-letter-growth`, `servicebus-deadletters`.*

1. List dead letters (admin token): `GET /api/<service>/v1/ops/dead-letters` — returns message ID, event type, reason.
2. Reason `EVENT_INVALID`: a producer emitted an event that breaks its schema. Find the producer version from the
   event's `source`; fix and redeploy it. Do **not** redrive the invalid message.
3. Reason `MaxDeliveryCountExceeded`: search logs for the message ID; fix the handler or the missing data, then
   `POST /api/<service>/v1/ops/dead-letters/<message_id>/redrive`. Handlers are idempotent (`processed_events`), so redrive is safe.
4. Azure only: Service Bus Explorer in the portal shows the same DLQ; redrive through the API so audit is kept.
5. Recovery check: dead-letter count stops growing; Dashboard 4 consumed rate catches up with published.

## RB-05 Outbox backlog growing
*Alert: `outbox-backlog`.*

1. Backlog in one service → its relay cannot publish: check Service Bus availability and the app's `Azure Service Bus Data Sender` role.
2. `GET /api/<service>/v1/ops/messaging` shows backlog, oldest unsent age and last relay error.
3. Fix the cause; the relay drains automatically (rows are kept until sent; nothing is lost).

## RB-06 Agent failures, guardrail spikes or stuck approvals
*Alerts: `agent-failures`, `approval-queue-age`.*

1. Dashboard 5: one agent or all? Failures with `TOOL_ERROR` → the MCP tool's backing service (RB-01).
2. All agents failing with `LLM_*` codes → RB-07. Agents fall back to deterministic paths, so users still get answers.
3. Guardrail blocks spiking from one user → possible prompt-injection probing; review in Dashboard 6 and RB-08.
4. Approvals waiting > 30 min: notify the approving role (doctor, pharmacist, billing officer) via the operations
   channel. Expired approvals are never executed automatically (`APPROVAL_EXPIRED`).
5. Kill switch: set `AGENTS_ENABLED=false` on the orchestrator (`az containerapp update --set-env-vars`) to stop
   all agent actions while keeping the core platform running.

## RB-07 Azure OpenAI throttling or errors
*Alerts: `llm-throttling`, `openai-429`.*

1. Check deployment TPM quota against Dashboard 5 tokens per agent.
2. Raise `chatCapacity` in `openai.bicep`, or lower per-agent daily budgets (`DAILY_TOKEN_BUDGET`).
3. Content-filter errors on legitimate clinical text: record the prompt version and request ID; do not disable filters.

## RB-08 Authentication failures or unusual access
*Alerts: `auth-failure-spike`, `forbidden-access-spike`.*

1. Dashboard 6: failures by reason; denied access by role and pseudonymous actor reference.
2. Many `invalid_password` for one account → account lock already applies (`AUTH_LOCKED`); for many accounts from one
   source → add an APIM IP filter and tell the security officer.
3. Many patient-scope denials from one staff account → possible misuse. Suspend the account
   (`PATCH /api/identity/v1/users/<id> {"active": false}`), preserve the audit log, escalate to the privacy officer.
4. Token signature errors after a key rotation → identity service must publish both old and new keys in JWKS until
   old tokens expire (15 minutes).

## RB-09 PostgreSQL CPU, connections or conflicts
*Alerts: `postgres-cpu`, `postgres-connections`.*

1. Azure portal → Query Performance Insight for the slowest queries per database.
2. Connection failures: per-service pool is 5 + 5 overflow; replicas × 10 must stay under `max_connections`.
   Lower `maxReplicas` or the pool size before scaling the server.
3. Scale up the SKU in `postgres.bicep` (`skuName`) — a restart of a few minutes; announce it first.

## RB-10 Configuration or secret problems
*Symptom: service exits at start with `CONFIG_ERROR`, or Key Vault reference shows "secret not found".*

1. `az containerapp show -g <rg> -n <app> --query properties.configuration.secrets`.
2. Re-run `infra/scripts/seed_keyvault.sh` (keeps existing values; `ROTATE=1` regenerates them).
3. Restart the revision: `az containerapp revision restart`.

## RB-11 Bad release — roll back
1. `az containerapp revision list -g <rg> -n <app> -o table` and find the last good revision.
2. `az containerapp ingress traffic set -g <rg> -n <app> --revision-weight <good-revision>=100`.
3. Database migrations are additive (expand → migrate → contract), so the previous revision works with the newer schema.
4. The deploy workflow does steps 1–2 automatically when the post-deploy smoke test fails.

## Failure-recovery drills
Automated in `tests/resilience` and run nightly; see `docs/testing/test_report.md` for the latest results.

| Drill | How | Expected |
|---|---|---|
| Stop lab service mid-flow | kill lab, order a test, restart | EMR order stays in outbox; event delivered after restart; no duplicate order |
| Malformed event | inject invalid JSON into a subscription | Dead-lettered with `EVENT_INVALID`; consumer keeps processing others |
| Handler keeps failing | event referencing unknown data | 10 attempts with back-off, then DLQ; redrive after fix succeeds once |
| Duplicate delivery | publish same message ID twice | Processed once (`processed_events`) |
| Broker down | stop broker database | Services stay up; outbox grows; drains on recovery |
| Dependency down | stop staff service | Booking returns `DEP_UNAVAILABLE` quickly; circuit opens; recovers on restart |
