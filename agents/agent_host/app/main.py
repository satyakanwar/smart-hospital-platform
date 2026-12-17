"""A2A host: runs ONE specialised agent (AGENT_NAME) as its own service with an Agent Card and a
JSON-RPC `message/send` endpoint. The caller's identity comes from the verified bearer token, never
from the message body."""
from __future__ import annotations

import os

from fastapi import FastAPI

from agent_common.a2a import a2a_router
from agent_common.base import AgentRequest, Caller
from agent_common.config import AgentSettings
from agent_common.registry import load
from sh_common.auth import decode_token
from sh_common.config import set_settings
from sh_common.errors import Unauthorized
from sh_common.logging import setup_logging
from sh_common.telemetry import setup_telemetry

AGENT_NAME = os.environ.get("AGENT_NAME", "concierge")
settings = AgentSettings(service_name=f"{AGENT_NAME.replace('_', '-')}-agent")
set_settings(settings)
setup_logging(settings.service_name, settings.log_level)
agent = load(AGENT_NAME)

STATE = {"ok": "completed", "escalated": "completed", "needs_input": "input-required",
         "needs_approval": "input-required", "blocked": "rejected", "failed": "failed"}


async def handle(data: dict, token: str | None, context_id: str):
    if not token:
        return "rejected", {"status": "blocked", "message": "A bearer token is required", "agent": agent.name}
    try:
        p = decode_token(token)
    except Unauthorized as exc:
        return "rejected", {"status": "blocked", "message": exc.message, "agent": agent.name}
    req = AgentRequest(intent=data.get("intent", ""), text=data.get("text", ""), params=data.get("params", {}),
                       state=data.get("state", {}),
                       caller=Caller(sub=p.sub, role=p.role, patient_id=p.patient_id, staff_id=p.staff_id))
    result = await agent.run(req, token)
    return STATE[result.status], result.model_dump(mode="json")


app = FastAPI(title=agent.title, description=agent.description)
setup_telemetry(settings.service_name, app=app)
app.include_router(a2a_router(agent.card, handle))


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "agent": AGENT_NAME}


@app.get("/ready")
async def ready() -> dict:
    return {"status": "ready", "agent": AGENT_NAME, "llm": agent.llm.available}
