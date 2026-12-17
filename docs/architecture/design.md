# Architecture and design

## Context

CityCare Multi-Specialty Hospital (fictional) needs one platform for patients, doctors, nurses, reception,
laboratory, pharmacy, billing and administration, with AI assistance that saves staff time without taking
clinical or financial decisions. All data is synthetic.

## Building blocks

```
Browser (React portals)
   │  HTTPS, JWT
   ▼
Azure API Management ──(local: FastAPI gateway with the same policies)
   │  validate JWT · rate limit · size limit · correlation id
   ▼
┌───────────── Container Apps environment (internal ingress) ─────────────┐
│ identity  patient  staff  appointment  emr  lab  pharmacy  billing      │
│ bed  notification        orchestrator ─A2A→ 7 agents ─MCP→ mcp-tools    │
└───────┬───────────────────────┬──────────────────────────┬──────────────┘
        │ own database each     │ outbox → topics          │ RAG
        ▼                       ▼                          ▼
 PostgreSQL Flexible Server   Azure Service Bus        Azure AI Search + Blob
 (11 databases)               (10 topics, 22 subs)     Azure OpenAI
```

Everything emits OpenTelemetry traces, metrics and JSON logs to Application Insights / Log Analytics
(locally: OTel Collector → Jaeger + Prometheus → Grafana).

## Key decisions (details in `docs/adr`)

| # | Decision | Why |
|---|---|---|
| 001 | Database per service, no cross-service joins | Independent change and scaling; ownership is clear |
| 002 | Transactional outbox + idempotent consumers | No lost or double-applied events when a service or the bus fails |
| 003 | Local PostgreSQL broker that mimics Service Bus | Full event flow without Azure or Docker; same code path via `Broker` interface |
| 004 | Own identity service issuing RS256 JWTs, JWKS published | Works offline and in CI; APIM validates the same tokens; can be swapped for Entra ID |
| 005 | Rules decide safety, models only draft | Emergencies, allergies and interactions must not depend on a model |
| 006 | Human approval for anything with clinical or financial effect (L1/L2/L3) | Case study governance; enforced in the orchestrator graph |
| 007 | Bicep for IaC | Native to Azure, no state file, compiles in CI |
| 008 | Pseudonymous `patient_ref` (keyed HMAC) in events, logs and traces | Observability without spreading personal data |

## Service responsibilities

| Service | Owns | Publishes | Consumes |
|---|---|---|---|
| Identity | users, roles, refresh tokens, lockout | – | – |
| Patient | demographics, contacts, consents, MRN | PatientRegistered, PatientUpdated | – |
| Doctor & Staff | departments, staff, schedules, slots | SlotsPublished, SlotBlocked | AppointmentBooked/Cancelled/Rescheduled (slot state) |
| Appointment | bookings, check-in, waitlist | AppointmentBooked, AppointmentRescheduled, AppointmentCancelled, PatientCheckedIn, AppointmentNoShow | SlotBlocked |
| EMR | encounters, notes, diagnoses, vitals, allergies, orders, prescriptions, summaries | LabOrdered, PrescriptionIssued, EncounterClosed | patient, check-in, lab, pharmacy and bed events |
| Laboratory | test catalogue, orders, samples, results, critical alerts | LabResultReady, CriticalLabValueDetected, CriticalLabValueAcknowledged | LabOrdered |
| Pharmacy & Inventory | formulary, stock batches, dispensing, safety checks | MedicationDispensed, StockBelowReorderLevel | PrescriptionIssued |
| Billing & Insurance | tariffs, charges, invoices (PDF), payments, claims, discharge saga | InvoiceGenerated, PaymentReceived, ClaimPrechecked | patient, EMR, lab, pharmacy and bed events |
| Bed & Ward | wards, beds, admissions, transfers | PatientAdmitted, PatientTransferred, PatientDischarged | – |
| Notification | templates, messages, delivery attempts | NotificationSent, NotificationFailed | appointment, lab, pharmacy, billing, bed and agent events |
| Orchestrator | conversations, approvals, escalations, agent runs | ApprovalRequested, ApprovalDecided | LabResultReady, EncounterClosed (agent drafts) |

Full catalogue with payload fields: `events/CATALOG.md`.

## Main flows

**Booking (scenario 1).** Portal or Concierge Agent → Appointment Service checks the slot with Staff Service,
inserts the booking (a partial unique index makes double booking impossible), writes AppointmentBooked to the
outbox in the same transaction → relay publishes → Staff marks the slot booked, Notification sends the
confirmation, EMR prepares the encounter on check-in.

**Critical lab value (scenario 3).** Lab result above a critical limit → CriticalLabValueDetected → urgent doctor
notification; a watchdog raises `lab.critical_alert_late` (paging alert) if it is not acknowledged within
15 minutes. The Lab Results Agent drafts a patient explanation that a doctor must approve.

**Discharge (scenario 5).** PatientDischarged drives the billing saga: add bed-day charges → build the IPD invoice
from every open charge of the stay → claim pre-check on request. If the admission was cancelled, the
compensating step voids the stay's open charges instead. Saga progress is visible on dashboard 4.

**Assistant turn.** Input guard (rules, then optional model screen) → route by role and intent → A2A call to
the agent → the agent uses only its allow-listed MCP tools with the caller's own token → output guard →
if the result changes anything, an approval request pauses the LangGraph run (`interrupt`) until the right role
decides → execute with the approver's token → audit.

## Security model

- Tokens: RS256, 15-minute access tokens, rotating refresh tokens, account lockout, JWKS + OpenID discovery.
- Authorisation in every service (never only at the gateway): role checks plus patient scope; denials audited.
- Service-to-service: client-credentials tokens with the `service` role; user tokens forwarded when acting
  for a user, so agents can never see more than the user can.
- Secrets in Key Vault, read by managed identity; nothing secret in images, templates or the repository.
- Append-only audit tables (trigger blocks UPDATE/DELETE) in every service database.
- AI: deterministic red flags and injection screening, tool allow-lists, untrusted-data wrapping for retrieved
  text, output checks (no diagnosis, dosing or contact details), kill switch, per-agent token budgets.

## Failure handling

Timeouts, retries with back-off and circuit breakers on every synchronous call; at-least-once messaging with
idempotent handlers; dead-letter queues with redrive; schema validation on consume; readiness probes that
check dependencies. Drills for each are in `tests/resilience` and `docs/operations/runbook.md`.
