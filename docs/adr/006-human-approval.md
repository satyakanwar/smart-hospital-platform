# ADR 006: Human approval for actions with clinical or financial effect

**Status:** accepted

**Decision.** Autonomy levels: L1 (inform: FAQ, triage suggestion, explanations), L2 (prepare, human decides:
clinical summaries, patient-facing result explanations, claim pre-checks, prescription safety reviews),
L3 (act after confirmation: booking, cancelling, rescheduling by the patient themselves). L2 results create an
approval record and the LangGraph run pauses with `interrupt()`; only the approving role can resume it, and the
action executes with the approver's token. Approvals expire and are never executed after expiry.

**Consequences.** Every AI-initiated change has a named human decision in the audit log.
