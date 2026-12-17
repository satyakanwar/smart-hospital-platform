"""Base agent: identity, autonomy level, telemetry, output guardrails and structured results."""
from __future__ import annotations

import logging
import time
from typing import Any, Literal

from pydantic import BaseModel, Field

from sh_common.errors import AppError, GuardrailBlocked
from sh_common.metrics import M
from sh_common.telemetry import tracer

from .a2a import AgentCard, Skill
from .guardrails import AI_LABEL, check_output, mask_pii, record_block
from .llm import LLM
from .mcp_client import ToolClient
from .rag import Retriever, get_retriever

log = logging.getLogger(__name__)


class Caller(BaseModel):
    sub: str
    role: str
    patient_id: str | None = None
    staff_id: str | None = None


class Citation(BaseModel):
    source: str
    title: str
    snippet: str = ""


class ProposedAction(BaseModel):
    """An L2 action: prepared by the agent, executed only after the named role approves."""
    kind: str  # e.g. discharge_summary, result_explanation, claim_submission
    approver_role: str
    approver_staff_id: str | None = None
    summary: str
    steps: list[dict]  # [{"tool": "emr.save_summary", "args": {...}}]
    editable_field: str | None = None  # which arg the approver may edit (e.g. content)


class AgentRequest(BaseModel):
    intent: str
    text: str = ""
    params: dict[str, Any] = Field(default_factory=dict)
    caller: Caller
    state: dict[str, Any] = Field(default_factory=dict)  # per-conversation working state (no tokens)


class AgentResult(BaseModel):
    agent: str
    status: Literal["ok", "needs_input", "needs_approval", "escalated", "blocked", "failed"] = "ok"
    message: str
    data: dict[str, Any] = Field(default_factory=dict)
    citations: list[Citation] = Field(default_factory=list)
    proposed_action: ProposedAction | None = None
    state: dict[str, Any] = Field(default_factory=dict)
    autonomy: str = "L1"
    llm_used: bool = False
    ai_generated: bool = True
    label: str = AI_LABEL


class BaseAgent:
    name = "agent"
    title = "Agent"
    description = ""
    autonomy = "L1"
    patient_facing = False
    skills: list[Skill] = []

    def __init__(self, retriever: Retriever | None = None) -> None:
        self.llm = LLM(self.name)
        self._retriever = retriever

    @property
    def kb(self) -> Retriever:
        if self._retriever is None:
            self._retriever = get_retriever()
        return self._retriever

    def card(self, url: str) -> AgentCard:
        return AgentCard(name=self.title, description=self.description, url=url, skills=self.skills)

    async def handle(self, req: AgentRequest, tools: ToolClient) -> AgentResult:  # pragma: no cover
        raise NotImplementedError

    async def run(self, req: AgentRequest, token: str | None, tools: ToolClient | None = None) -> AgentResult:
        tools = tools or ToolClient(self.name, token)
        start = time.perf_counter()
        with tracer().start_as_current_span("agent.run") as span:
            span.set_attribute("agent", self.name)
            span.set_attribute("intent", req.intent)
            try:
                result = await self.handle(req, tools)
                check = check_output(result.message, patient_facing=self.patient_facing)
                if check.blocked:
                    for rule in check.rules:
                        record_block(self.name, rule)
                    log.warning("agent.output_blocked", extra={"agent": self.name, "rules": check.rules})
                    result = AgentResult(agent=self.name, status="blocked", autonomy=self.autonomy,
                                         message="I can't share that response. A member of staff can help you "
                                                 "with this question.", data={"rules": check.rules})
                result.agent, result.autonomy = self.name, self.autonomy
            except GuardrailBlocked as exc:
                record_block(self.name, "tool_not_allowed")
                result = AgentResult(agent=self.name, status="blocked", message=str(exc), autonomy=self.autonomy)
            except AppError as exc:
                log.warning("agent.failed", extra={"agent": self.name, "error_code": exc.code})
                status = "blocked" if exc.status in (401, 403) else "failed"
                msg = ("You are not allowed to access that information." if status == "blocked" else
                       "I couldn't complete that right now. Please try again or contact the help desk.")
                result = AgentResult(agent=self.name, status=status, message=msg, autonomy=self.autonomy,
                                     data={"error_code": exc.code})
            duration = (time.perf_counter() - start) * 1000
            span.set_attribute("status", result.status)
            M.agent_runs().add(1, {"agent": self.name, "status": "ok" if result.status in (
                "ok", "needs_input", "needs_approval", "escalated") else result.status})
            M.agent_duration_ms().record(duration, {"agent": self.name})
            log.info("agent.run", extra={"agent": self.name, "intent": req.intent, "status": result.status,
                                         "llm_used": result.llm_used, "duration_ms": round(duration, 1),
                                         "tool_calls": len(tools.calls)})
            return result

    # helpers -----------------------------------------------------------------------------------
    def masked(self, text: str) -> str:
        return mask_pii(text)
