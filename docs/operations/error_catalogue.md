# Error catalogue

Every API error has the same body, so clients, logs and dashboards can rely on one shape:

```json
{ "error": { "code": "SLOT_TAKEN", "message": "The selected slot is no longer available", "correlation_id": "c-1f2e…" } }
```

The `code` is also written to the request span (`error.code`) and to the log line (`error_code`), so a
user-reported correlation ID leads straight to the trace and the logs. Messages never contain personal data.

| Code | HTTP | Raised by | Meaning | What the caller should do | Runbook |
|---|---|---|---|---|---|
| `AUTH_INVALID` | 401 | all, gateway, APIM | Token missing, expired, wrong issuer, audience or signature | Refresh the token or sign in again | RB-08 |
| `AUTH_FORBIDDEN` | 403 | all | Role or patient scope does not allow this action (audited) | Do not retry; ask for the right role | RB-08 |
| `AUTH_LOCKED` | 423 | identity | Too many failed sign-ins; account locked for 15 minutes | Wait, or ask an administrator to unlock | RB-08 |
| `VALIDATION_ERROR` | 422 | all | Request body or query failed validation; `details` lists fields | Fix the input | – |
| `BUSINESS_RULE` | 422 | all | A domain rule rejected the request (for example discharge with open orders) | Read the message; change the workflow step | – |
| `NOT_FOUND` | 404 | all | Resource does not exist or is outside the caller's scope | Check the identifier | – |
| `DB_CONFLICT` | 409 | all | Unique constraint or optimistic-lock conflict | Reload and retry | RB-09 |
| `SLOT_TAKEN` | 409 | appointment | Another booking won the slot (T1 concurrency test) | Offer the next free slot | RB-02 |
| `SLOT_UNAVAILABLE` | 409 | appointment | Slot blocked, in the past or doctor on leave | Pick another slot | – |
| `PATIENT_CLASH` | 409 | appointment | Patient already booked at an overlapping time | Pick another time | – |
| `BED_UNAVAILABLE` | 409 | bed | No free bed of the requested type | Choose another ward or bed type | – |
| `STOCK_INSUFFICIENT` | 409 | pharmacy | Not enough unexpired stock to dispense | Partial dispense or substitute after pharmacist review | – |
| `CLAIM_NOT_READY` | 422 | billing | Claim pre-check failed (missing documents, uncovered items) | Complete the listed items | – |
| `RATE_LIMITED` | 429 | gateway, APIM | Per-user rate limit exceeded | Back off and retry after `Retry-After` | RB-01 |
| `PAYLOAD_TOO_LARGE` | 413 | gateway, APIM | Body above 1 MB | Upload documents through the document endpoint | – |
| `DEP_UNAVAILABLE` | 503 | all (ServiceClient, gateway) | A dependency is down or its circuit breaker is open | Retry later; the UI shows a degraded banner | RB-01 |
| `DEP_TIMEOUT` | 504 | all | A dependency did not answer within the timeout | Retry later | RB-02 |
| `CONFIG_ERROR` | 500 | startup | Required configuration missing (secrets, keys); service refuses to start | Fix configuration / Key Vault | RB-10 |
| `INTERNAL_ERROR` | 500 | all | Unhandled error; logged with stack trace and correlation ID | Report the correlation ID | RB-01 |
| `GUARDRAIL_BLOCKED` | 422 | orchestrator, agents | Input or output guardrail refused the request (prompt injection, out of scope, diagnosis) | Rephrase; staff can review in the audit trail | RB-06 |
| `TOOL_ERROR` | 502 | agents (MCP client) | An MCP tool call failed; the tool's own code is in the message when available | Agent retries once, then escalates to a human | RB-06 |
| `LLM_TIMEOUT` | – | agents | Model call timed out; the agent falls back to its deterministic path | None (transparent) | RB-07 |
| `LLM_BUDGET` | – | agents | Daily token budget reached; deterministic fallback used | Raise budget or wait for reset | RB-07 |
| `LLM_DISABLED` | – | agents | No model configured (`LLM_PROVIDER=none`); deterministic fallback used | Expected locally | – |
| `LLM_PARSE` | – | agents | Model output did not match the schema; fallback used | Review prompt version | RB-07 |
| `AGENTS_DISABLED` | 503 | orchestrator | Kill switch is on (`AGENTS_ENABLED=false`); core services unaffected | Use the normal screens | RB-06 |
| `APPROVAL_EXPIRED` | – | orchestrator | A human approval was not decided in time; the action was not executed | Re-run the request | RB-06 |

## Messaging dead-letter reasons

| Reason | Set by | Meaning | Action |
|---|---|---|---|
| `EVENT_INVALID` | consumer | Body is not JSON, or fails the event's JSON Schema in `events/schemas` | Fix the producer; then discard (never redrive an invalid event unchanged) — RB-04 |
| `MaxDeliveryCountExceeded` | broker | Handler failed 10 times (exponential back-off between attempts) | Find the cause in the logs by message ID, fix, then redrive — RB-04 |
| `UNKNOWN_EVENT` | consumer | Subscriber received an event type it has no handler for | Topology and handler map out of sync — RB-04 |
