"""Orchestrator API: chat, structured agent runs, approvals inbox, advisories, escalations, memory and
knowledge-base administration."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from langgraph.types import Command
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from agent_common.rag import ingest_directory
from sh_common.app import SessionDep
from sh_common.audit import audit
from sh_common.auth import Principal, Role, current_principal, require_roles
from sh_common.errors import AppError, BusinessRuleViolation, Forbidden, NotFound, ValidationFailed
from sh_common.http_client import ServiceClient
from sh_common.messaging import publish_event
from sh_common.metrics import M

from .config import ROLE_AGENTS, agent_url, settings
from .graph import deps
from .models import Advisory, AgentRun, Approval, Conversation, Escalation, Preference

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", tags=["agents"])
User = Annotated[Principal, Depends(current_principal)]


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: str | None = None


class RunIn(BaseModel):
    intent: str = Field(max_length=40)
    params: dict = Field(default_factory=dict)
    text: str = Field(default="", max_length=2000)


class DecisionIn(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    edited_content: str | None = Field(default=None, max_length=20000)
    reason: str | None = Field(default=None, max_length=300)


def caller_of(p: Principal) -> dict:
    return {"sub": p.sub, "role": p.role, "patient_id": p.patient_id, "staff_id": p.staff_id}


async def run_turn(request: Request, p: Principal, *, conversation_id: str, message: str,
                   explicit: dict | None = None) -> dict:
    graph = request.app.state.graph
    async with request.app.state.db.sessionmaker() as s, s.begin():
        conv = await s.get(Conversation, conversation_id, with_for_update=True)
        if conv is None:
            conv = Conversation(id=conversation_id, owner_sub=p.sub, owner_role=p.role, turns=0)
            s.add(conv)
        elif conv.owner_sub != p.sub:
            raise Forbidden("This conversation belongs to someone else")
        prev = f"{conversation_id}:t{conv.turns}" if conv.turns else None
        conv.turns += 1
        conv.last_activity = datetime.now(timezone.utc)
        thread = f"{conversation_id}:t{conv.turns}"
    memory = {}
    if prev:  # short-term memory: carry forward the previous turn's working state from its checkpoint
        snap = await graph.aget_state({"configurable": {"thread_id": prev}})
        memory = {k: snap.values.get(k) for k in ("agent_state", "history") if snap.values.get(k) is not None}
    state = {"thread_id": thread, "caller": caller_of(p), "message": message, "explicit": explicit, **memory}
    out = await graph.ainvoke(state, {"configurable": {"thread_id": thread, "token": p.raw_token}})
    reply = out.get("reply") or {"status": "needs_approval", "message": out["result"]["message"],
                                 "agent": out.get("agent"), "approval_id": out.get("approval_id"),
                                 "citations": out["result"].get("citations", []), "data": out["result"].get("data")}
    return {"conversation_id": conversation_id, **reply}


def _require_enabled() -> None:
    if not settings.agents_enabled:
        raise AppError("AI assistance is switched off. Core hospital services are unaffected.",
                       code="AGENTS_DISABLED", status=503)


@router.post("/chat")
async def chat(body: ChatIn, request: Request, p: User) -> dict:
    _require_enabled()
    return await run_turn(request, p, conversation_id=body.conversation_id or str(uuid.uuid4()), message=body.message)


@router.post("/agents/{agent}/run")
async def run_agent(agent: str, body: RunIn, request: Request, p: User) -> dict:
    """Structured invocation from staff screens (e.g. 'Draft discharge summary', 'Pre-check claim')."""
    _require_enabled()
    if agent not in ROLE_AGENTS:
        raise NotFound("Unknown agent")
    return await run_turn(request, p, conversation_id=str(uuid.uuid4()), message=body.text,
                          explicit={"agent": agent, "intent": body.intent, "params": body.params})


@router.get("/chat/{conversation_id}")
async def history(conversation_id: str, request: Request, p: User) -> dict:
    async with request.app.state.db.sessionmaker() as s:
        conv = await s.get(Conversation, conversation_id)
    if conv is None or conv.owner_sub != p.sub:
        raise NotFound("Conversation not found")
    snap = await request.app.state.graph.aget_state({"configurable": {"thread_id": f"{conversation_id}:t{conv.turns}"}})
    return {"conversation_id": conversation_id, "history": snap.values.get("history", [])}


# --- approvals -----------------------------------------------------------------------------------
APPROVER_ROLES = (Role.DOCTOR, Role.PHARMACIST, Role.BILLING, Role.NURSE, Role.ADMIN)


def _visible(a: Approval, p: Principal) -> bool:
    if p.role == Role.ADMIN:
        return True
    return a.approver_role == p.role and (a.approver_staff_id in (None, p.staff_id))


def approval_out(a: Approval) -> dict:
    return {k: getattr(a, k) for k in ("id", "agent", "kind", "approver_role", "approver_staff_id", "summary",
                                       "draft", "editable_field", "citations", "status", "decision_reason",
                                       "edited", "outcome", "created_at", "expires_at", "decided_at")}


@router.get("/approvals")
async def list_approvals(session: SessionDep, p: Annotated[Principal, Depends(require_roles(*APPROVER_ROLES))],
                         status: str = Query(default="pending")) -> list[dict]:
    rows = (await session.execute(select(Approval).where(Approval.status.in_(status.split(",")))
                                  .order_by(Approval.created_at.desc()).limit(100))).scalars()
    return [approval_out(a) for a in rows if _visible(a, p)]


@router.get("/approvals/{approval_id}")
async def get_approval(approval_id: str, session: SessionDep,
                       p: Annotated[Principal, Depends(require_roles(*APPROVER_ROLES))]) -> dict:
    a = await session.get(Approval, approval_id)
    if a is None or not _visible(a, p):
        raise NotFound("Approval not found")
    return approval_out(a)


@router.post("/approvals/{approval_id}/decide")
async def decide(approval_id: str, body: DecisionIn, request: Request,
                 p: Annotated[Principal, Depends(require_roles(*APPROVER_ROLES))]) -> dict:
    async with request.app.state.db.sessionmaker() as s, s.begin():
        a = await s.get(Approval, approval_id, with_for_update=True)
        if a is None or not _visible(a, p) or p.role == Role.ADMIN and a.approver_role != Role.ADMIN:
            raise NotFound("Approval not found")
        if a.status != "pending":
            raise BusinessRuleViolation(f"Approval is already {a.status}")
        if body.edited_content is not None and not a.editable_field:
            raise ValidationFailed("This approval has no editable content")
        now = datetime.now(timezone.utc)
        a.status = "approved" if body.decision == "approve" else "rejected"
        a.decided_by, a.decided_at, a.decision_reason = p.sub, now, body.reason
        a.edited = body.edited_content is not None and body.edited_content != a.draft
        wait_ms = int((now - a.created_at).total_seconds() * 1000)
        publish_event(s, "ApprovalDecided", {"approval_id": a.id, "agent": a.agent, "outcome": a.status,
                                             "decided_by_role": p.role, "wait_ms": wait_ms})
        audit(s, p, "approve" if a.status == "approved" else "reject", f"agent_{a.kind}", a.id, purpose="hitl")
        thread = a.thread_id
    M.agent_approvals().add(1, {"agent": a.agent, "outcome": a.status})
    M.agent_approval_wait_ms().record(wait_ms, {"agent": a.agent})
    out = await request.app.state.graph.ainvoke(
        Command(resume={"decision": body.decision, "edited_content": body.edited_content}),
        {"configurable": {"thread_id": thread, "approver_token": p.raw_token}})
    outcome = out.get("outcome") or {}
    async with request.app.state.db.sessionmaker() as s, s.begin():
        a = await s.get(Approval, approval_id)
        a.outcome = outcome
        if body.decision == "approve" and not outcome.get("executed"):
            a.status = "failed"
    log.info("approval.decided", extra={"agent": a.agent, "kind": a.kind, "outcome": a.status, "wait_ms": wait_ms})
    return approval_out(a)


async def expire_approvals(app) -> int:
    now = datetime.now(timezone.utc)
    async with app.state.db.sessionmaker() as s, s.begin():
        rows = (await s.execute(select(Approval).where(Approval.status == "pending", Approval.expires_at < now)
                                .with_for_update(skip_locked=True))).scalars().all()
        for a in rows:
            a.status, a.decided_at, a.decision_reason = "expired", now, "approval window elapsed"
            publish_event(s, "ApprovalDecided", {"approval_id": a.id, "agent": a.agent, "outcome": "expired"})
            M.agent_approvals().add(1, {"agent": a.agent, "outcome": "expired"})
            log.warning("approval.expired", extra={"agent": a.agent, "kind": a.kind, "error_code": "APPROVAL_EXPIRED"})
    for a in rows:
        await app.state.graph.ainvoke(Command(resume={"decision": "expired"}),
                                      {"configurable": {"thread_id": a.thread_id}})
    return len(rows)


# --- advisories, escalations, agents, stats -------------------------------------------------------
@router.get("/advisories")
async def advisories(subject: str, session: SessionDep,
                     _: Annotated[Principal, Depends(require_roles(Role.PHARMACIST, Role.DOCTOR))]) -> list[dict]:
    rows = (await session.execute(select(Advisory).where(Advisory.subject == subject)
                                  .order_by(Advisory.created_at.desc()))).scalars()
    return [{"agent": r.agent, "message": r.message, "data": r.data, "citations": r.citations,
             "created_at": r.created_at} for r in rows]


@router.get("/escalations")
async def escalations(session: SessionDep, _: Annotated[Principal, Depends(require_roles(Role.NURSE, Role.DOCTOR,
                                                                                          Role.ADMIN))],
                      status: str = "open") -> list[dict]:
    rows = (await session.execute(select(Escalation).where(Escalation.status == status)
                                  .order_by(Escalation.created_at.desc()).limit(100))).scalars()
    return [{"id": e.id, "rules": e.rules, "channel": e.channel, "patient_id": e.patient_id, "status": e.status,
             "created_at": e.created_at} for e in rows]


@router.post("/escalations/{escalation_id}/acknowledge")
async def ack_escalation(escalation_id: str, session: SessionDep,
                         p: Annotated[Principal, Depends(require_roles(Role.NURSE, Role.DOCTOR))]) -> dict:
    e = await session.get(Escalation, escalation_id, with_for_update=True)
    if e is None:
        raise NotFound("Escalation not found")
    e.status, e.acknowledged_by, e.acknowledged_at = "acknowledged", p.sub, datetime.now(timezone.utc)
    audit(session, p, "acknowledge", "escalation", e.id, patient_id=e.patient_id, purpose="triage")
    await session.commit()
    return {"id": e.id, "status": e.status}


@router.get("/agents")
async def agents(request: Request, _: User) -> list[dict]:
    out = []
    for name in ROLE_AGENTS:
        try:
            card = await deps.a2a.card(agent_url(name))
            out.append({"agent": name, "status": "up", "card": card})
        except Exception:
            out.append({"agent": name, "status": "down", "card": None})
    return out


@router.get("/agent-stats")
async def agent_stats(session: SessionDep, _: Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.SRE))],
                      hours: int = Query(default=24, ge=1, le=720)) -> dict:
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    runs = (await session.execute(select(AgentRun.agent, AgentRun.status, func.count(), func.avg(AgentRun.duration_ms))
                                  .where(AgentRun.created_at >= since).group_by(AgentRun.agent, AgentRun.status))).all()
    appr = (await session.execute(select(Approval.agent, Approval.status, func.count()).where(
        Approval.created_at >= since).group_by(Approval.agent, Approval.status))).all()
    blocks = (await session.execute(select(func.count()).select_from(AgentRun).where(
        AgentRun.created_at >= since, AgentRun.status.in_(("blocked", "escalated"))))).scalar_one()
    by_agent: dict[str, dict] = {}
    for agent, status, n, avg in runs:
        d = by_agent.setdefault(agent, {"runs": 0, "by_status": {}, "avg_ms": 0.0})
        d["avg_ms"] = round((d["avg_ms"] * d["runs"] + float(avg) * n) / (d["runs"] + n), 1)
        d["runs"] += n
        d["by_status"][status] = n
    for d in by_agent.values():
        ok = sum(v for k, v in d["by_status"].items() if k not in ("failed",))
        d["success_rate"] = round(ok / d["runs"], 3) if d["runs"] else None
    approvals: dict[str, dict] = {}
    for agent, status, n in appr:
        approvals.setdefault(agent, {})[status] = n
    return {"window_hours": hours, "agents": by_agent, "approvals": approvals, "guardrail_or_escalation_runs": blocks}


# --- memory (consent-based long-term preferences) -------------------------------------------------
class PreferenceIn(BaseModel):
    language: str | None = Field(default=None, max_length=16)
    reminder_channel: str | None = Field(default=None, pattern="^(sms|email)$")
    preferred_department: str | None = Field(default=None, max_length=20)


@router.get("/memory/preferences")
async def get_prefs(session: SessionDep, p: Annotated[Principal, Depends(require_roles(Role.PATIENT))]) -> dict:
    pref = await session.get(Preference, p.patient_id)
    return {"stored": pref is not None, **({k: getattr(pref, k) for k in ("language", "reminder_channel",
                                                                           "preferred_department")} if pref else {})}


@router.put("/memory/preferences")
async def put_prefs(body: PreferenceIn, session: SessionDep,
                    p: Annotated[Principal, Depends(require_roles(Role.PATIENT))]) -> dict:
    consents = await ServiceClient("patient-service", settings.patient_url).get(
        f"/v1/patients/{p.patient_id}/consents", token=p.raw_token)
    if not any(c["consent_type"] == "long_term_memory" and c["granted"] for c in consents):
        raise Forbidden("Long-term memory needs your consent (Profile > Consents > long-term memory)")
    pref = await session.get(Preference, p.patient_id) or Preference(patient_id=p.patient_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(pref, k, v)
    pref.updated_at = datetime.now(timezone.utc)
    session.add(pref)
    await session.commit()
    return {"stored": True, **body.model_dump(exclude_unset=True)}


@router.delete("/memory/preferences", status_code=204)
async def forget(session: SessionDep, p: Annotated[Principal, Depends(require_roles(Role.PATIENT))]) -> None:
    pref = await session.get(Preference, p.patient_id)
    if pref:
        await session.delete(pref)
        await session.commit()


# --- knowledge base ------------------------------------------------------------------------------
Admin = Annotated[Principal, Depends(require_roles(Role.ADMIN))]
ALLOWED_UPLOADS = {".md": 2_000_000, ".txt": 2_000_000, ".pdf": 10_000_000}


@router.post("/knowledge/ingest")
async def ingest(_: Admin) -> dict:
    return ingest_directory()


@router.post("/knowledge/documents", status_code=201)
async def upload(admin: Admin, file: UploadFile = File(...),
                 audience: str = Query(default="staff", pattern="^(public|staff|clinical|billing)$"),
                 doc_type: str = Query(default="policy", pattern="^[a-z_]{3,30}$")) -> dict:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_UPLOADS:
        raise ValidationFailed(f"Only {', '.join(ALLOWED_UPLOADS)} files are accepted")
    data = await file.read(ALLOWED_UPLOADS[suffix] + 1)
    if len(data) > ALLOWED_UPLOADS[suffix]:
        raise ValidationFailed("File too large")
    name = "".join(ch for ch in Path(file.filename).stem if ch.isalnum() or ch in "-_")[:60] or "document"
    target = Path(settings.knowledge_dir) / f"{name}{suffix}"
    if suffix == ".md" or suffix == ".txt":
        text = data.decode("utf-8", errors="replace")
        if not text.startswith("---"):
            text = f"---\nid: {name}\ntitle: {name.replace('_', ' ').title()}\naudience: {audience}\n" \
                   f"doc_type: {doc_type}\nversion: 1\n---\n{text}"
        target.write_text(text, encoding="utf-8")
    else:
        target.write_bytes(data)
    log.info("knowledge.uploaded", extra={"doc": target.name, "audience": audience})
    return {"document": target.name, **ingest_directory()}
