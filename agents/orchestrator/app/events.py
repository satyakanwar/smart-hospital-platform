"""Event-driven agent runs (subscription agent-platform). Uses the platform's service identity;
the result always goes to a human (approval inbox or advisory) - never straight to a patient."""
from __future__ import annotations

import asyncio
import logging

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from sh_common.auth import service_tokens
from sh_common.messaging import EventEnvelope

from .models import Advisory

log = logging.getLogger(__name__)
APP: dict = {}


async def _run(e: EventEnvelope, agent: str, intent: str, params: dict) -> dict:
    graph = APP["app"].state.graph
    token = await service_tokens.token()
    thread = f"event:{e.event_id}"
    state = {"thread_id": thread, "caller": {"sub": "svc:agent-platform", "role": "service"}, "message": "",
             "explicit": {"agent": agent, "intent": intent, "params": params}}
    return await graph.ainvoke(state, {"configurable": {"thread_id": thread, "token": token}})


async def on_critical(session: AsyncSession, e: EventEnvelope) -> None:
    """Lab Results Agent drafts the patient explanation; the ordering doctor approves its release."""
    await _run(e, "lab_results", "review_result", {"order_id": e.data["order_id"],
                                                    "ordering_doctor_id": e.data["ordering_doctor_id"]})


async def on_prescription(session: AsyncSession, e: EventEnvelope) -> None:
    out = await _run(e, "pharmacy_safety", "review_prescription", {"items": e.data["items"]})
    result = out.get("result", {})
    if result.get("status") in ("ok",):
        session.add(Advisory(subject=f"prescription:{e.data['prescription_id']}", agent="pharmacy_safety",
                             message=result["message"], data=result.get("data", {}),
                             citations=result.get("citations", [])))


HANDLERS = {"CriticalLabValueDetected": on_critical, "PrescriptionIssued": on_prescription}


async def _record_pending_age() -> None:
    """Gauge for the 'approval queue age' alert (case study 7.7)."""
    from sqlalchemy import func, select

    from sh_common.metrics import M

    from .graph import deps
    from .models import Approval

    async with deps.sessionmaker() as session:
        oldest = await session.scalar(select(func.min(Approval.created_at)).where(Approval.status == "pending"))
    from datetime import datetime, timezone
    age = (datetime.now(timezone.utc) - oldest).total_seconds() if oldest else 0.0
    M.approvals_pending_age_s().set(age, {"service": "orchestrator"})


async def approval_watch(app: FastAPI, stop: asyncio.Event) -> None:
    from .api import expire_approvals
    from .config import settings

    while not stop.is_set():
        try:
            await expire_approvals(app)
            await _record_pending_age()
        except Exception:
            log.exception("approval.watch_error")
        try:
            await asyncio.wait_for(stop.wait(), timeout=settings.approval_watch_interval_s)
        except asyncio.TimeoutError:
            pass
