# ADR 008: Pseudonymous patient reference in events, logs and traces

**Decision.** Events carry `patient_ref = "p_" + HMAC-SHA256(key, patient_id)[:12]` in the envelope; the key is in
Key Vault. Logs drop a list of personal-data keys and trace attributes are scrubbed in the collector. Event
payloads carry ids, never names or contact details; the Notification Service fetches contact details at send
time through a restricted API.

**Consequences.** Support staff can follow one patient's journey across services without seeing who it is.
Rotating the key breaks linkage across the rotation, which is acceptable.
