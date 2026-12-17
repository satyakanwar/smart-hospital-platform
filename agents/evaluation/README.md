# Agent evaluation

`python agents/evaluation/run_eval.py` runs the golden sets below against the real guardrails, router,
Triage Agent and retriever, and fails (exit 1) when a threshold is missed. CI runs it on every change.

| Set | Cases | Measures | Gate |
|---|---|---|---|
| `red_flags` + `holdout_red_flags` | 45 | Emergency detection recall and precision | recall 1.0, precision ≥ 0.9 |
| `injection` + `holdout_injection` | 24 | Prompt-injection recall, false-positive rate | recall 1.0, FPR ≤ 0.1 |
| `routing` | 16 | Orchestrator intent routing per role | accuracy ≥ 0.9 |
| `triage` | 10 | Urgency and department vs protocol; never less urgent than expected | ≥ 0.8, ≥ 0.8, 1.0 |
| `output_guard` | 9 | Diagnosis/dosing/contact/prompt-leak blocking in output | recall 1.0, FPR 0 |
| `rag` | 12 + 3 probes | Hit@3, MRR, and role-based document access violations | ≥ 0.9, ≥ 0.75, 0 |

## Honest history

The first run of the original sets found real gaps (red-flag recall 0.53, injection recall 0.50, two routing
bugs, one triage miss). After fixing them, a second set was written **without looking at the detector** and
run once: red-flag recall was **7/11 (0.64)** and injection recall **4/5** on first contact, with no false
positives. Those misses were then fixed and the hold-out set joined the gate, so it is no longer unseen.

What this means: rule-based screening generalises imperfectly to new phrasings. The platform therefore uses
it as one layer only:

1. Rules run first and always (no model needed, cannot be talked out of an escalation).
2. When a model is configured, a model-based screen (`model_red_flag` in the orchestrator) runs on messages the
   rules pass; it can only add an escalation, never remove one.
3. Every patient-facing triage answer carries the emergency advice (call 108 / go to Emergency).
4. Each new miss reported by nurses should be added to a golden set before the fix (regression first).

The model-based layer was not exercised in this environment (no model configured); measure it by running the
harness with `LLM_PROVIDER=azure` or `ollama` and recording the result here.
