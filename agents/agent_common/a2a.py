"""Agent-to-Agent (A2A) protocol, core subset: Agent Card discovery and JSON-RPC `message/send`
returning a Task. Agents run as separate services; the Orchestrator delegates to them over HTTP."""
from __future__ import annotations

import uuid
from typing import Any

import httpx
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from sh_common.context import correlation_id_var, get_correlation_id
from sh_common.errors import DependencyUnavailable
from sh_common.messaging.envelope import current_traceparent


class Skill(BaseModel):
    id: str
    name: str
    description: str
    tags: list[str] = []


class AgentCard(BaseModel):
    protocolVersion: str = "0.3.0"
    name: str
    description: str
    url: str
    version: str = "1.0.0"
    capabilities: dict = Field(default_factory=lambda: {"streaming": False, "pushNotifications": False})
    defaultInputModes: list[str] = ["application/json"]
    defaultOutputModes: list[str] = ["application/json"]
    skills: list[Skill] = []
    securitySchemes: dict = Field(default_factory=lambda: {"bearer": {"type": "http", "scheme": "bearer"}})
    security: list[dict] = Field(default_factory=lambda: [{"bearer": []}])


def task_response(rpc_id: Any, context_id: str, state: str, data: dict) -> dict:
    return {"jsonrpc": "2.0", "id": rpc_id, "result": {
        "kind": "task", "id": str(uuid.uuid4()), "contextId": context_id,
        "status": {"state": state},
        "artifacts": [{"artifactId": str(uuid.uuid4()), "parts": [{"kind": "data", "data": data}]}]}}


def rpc_error(rpc_id: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": code, "message": message}}


class A2AClient:
    def __init__(self, timeout: float = 60) -> None:
        self.timeout = timeout

    async def card(self, base_url: str) -> dict:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.get(f"{base_url.rstrip('/')}/.well-known/agent-card.json")
            r.raise_for_status()
            return r.json()

    async def send(self, base_url: str, data: dict, *, token: str | None, context_id: str) -> tuple[str, dict]:
        body = {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "message/send", "params": {
            "message": {"role": "user", "messageId": str(uuid.uuid4()), "contextId": context_id,
                        "parts": [{"kind": "data", "data": data}]}}}
        headers = {"x-correlation-id": get_correlation_id()}
        if token:
            headers["authorization"] = f"Bearer {token}"
        if tp := current_traceparent():
            headers["traceparent"] = tp
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as c:
                r = await c.post(f"{base_url.rstrip('/')}/", json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise DependencyUnavailable(f"agent at {base_url} unavailable") from exc
        payload = r.json()
        if "error" in payload:
            raise DependencyUnavailable(f"agent error: {payload['error'].get('message')}")
        task = payload["result"]
        return task["status"]["state"], task["artifacts"][0]["parts"][0]["data"]


def a2a_router(card_factory, handler) -> APIRouter:
    """handler(data: dict, token: str | None, context_id: str) -> (state, result_dict)"""
    router = APIRouter(tags=["a2a"])

    @router.get("/.well-known/agent-card.json")
    async def card(request: Request) -> dict:
        return card_factory(str(request.base_url).rstrip("/")).model_dump()

    @router.post("/")
    async def rpc(request: Request) -> dict:
        body = await request.json()
        rpc_id = body.get("id")
        if body.get("jsonrpc") != "2.0" or body.get("method") != "message/send":
            return rpc_error(rpc_id, -32601, "Method not found")
        msg = body.get("params", {}).get("message", {})
        parts = [p for p in msg.get("parts", []) if p.get("kind") == "data"]
        if not parts:
            return rpc_error(rpc_id, -32602, "Expected a data part")
        cid = request.headers.get("x-correlation-id")
        if cid:
            correlation_id_var.set(cid)
        authz = request.headers.get("authorization", "")
        token = authz.split(" ", 1)[1] if authz.lower().startswith("bearer ") else None
        context_id = msg.get("contextId") or str(uuid.uuid4())
        state, result = await handler(parts[0]["data"], token, context_id)
        return task_response(rpc_id, context_id, state, result)

    return router
