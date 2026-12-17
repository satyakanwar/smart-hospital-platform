# ADR 005: Rules decide safety; models only draft

**Status:** accepted

**Context.** Language models are useful for wording, summaries and routing but can miss or invent things.

**Decision.** Emergency red flags, allergy and interaction checks, critical lab limits, dose limits and insurance
rules are deterministic code and data. Models (Azure OpenAI or Ollama) may write drafts, explanations and routing
suggestions, always grounded in retrieved documents or tool results, always passed through output checks.
A model-based red-flag screen exists as an extra layer that can add, never remove, an escalation. With no model
configured every agent still works through its deterministic path.

**Consequences.** Safety behaviour is testable and reproducible (see `agents/evaluation`). Rule coverage must be
maintained: hold-out evaluation showed regex rules generalise imperfectly, which is why the model layer and the
always-present emergency advice exist.
