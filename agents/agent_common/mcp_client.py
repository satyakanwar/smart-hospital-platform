"""MCP tool client. Every call carries the end user's token (or the approver's, after approval),
is checked against the agent's allow-list, traced and counted."""
from __future__ import annotations

import json
import re
import logging
import time
from typing import Any

import httpx
from mcp.client.client import Client, streamable_http_client

from sh_common.context import get_correlation_id
from sh_common.errors import AppError, GuardrailBlocked
from sh_common.messaging.envelope import current_traceparent
from sh_common.metrics import M
from sh_common.telemetry import tracer

from .config import settings
from .guardrails import TOOL_ALLOWLIST, record_block

log = logging.getLogger(__name__)


class ToolError(AppError):
    code, status = "TOOL_ERROR", 502


class ToolClient:
    def __init__(self, agent: str, token: str | None, base_url: str | None = None, transport_factory=None) -> None:
        self.agent, self.token = agent, token
        self.base_url = (base_url or settings.mcp_tools_url).rstrip("/")
        self._transport_factory = transport_factory  # tests inject an in-memory server
        self.calls: list[dict] = []

    async def _invoke(self, domain: str, tool: str, args: dict) -> Any:
        headers = {"x-correlation-id": get_correlation_id()}
        if self.token:
            headers["authorization"] = f"Bearer {self.token}"
        if tp := current_traceparent():
            headers["traceparent"] = tp
        if self._transport_factory:
            async with Client(self._transport_factory(domain, headers)) as c:
                result = await c.call_tool(tool, args)
        else:
            async with httpx.AsyncClient(headers=headers, timeout=30) as hc:
                async with Client(streamable_http_client(f"{self.base_url}/mcp/{domain}/mcp", http_client=hc)) as c:
                    result = await c.call_tool(tool, args)
        texts = [getattr(p, "text", "") for p in result.content]
        if result.is_error:
            message = "".join(texts)[:300] or "tool failed"
            m = re.search(r"\b([A-Z][A-Z_]{3,}):", message)
            code = m.group(1) if m else "TOOL_ERROR"
            raise ToolError(message, code=code, status=403 if code.startswith("AUTH") else 502)
        sc = getattr(result, "structured_content", None)
        if isinstance(sc, dict):
            return sc.get("result", sc) if set(sc) == {"result"} else sc
        parsed = []
        for t in texts:  # without structured output, list items arrive as separate blocks
            try:
                parsed.append(json.loads(t))
            except ValueError:
                parsed.append(t)
        return parsed[0] if len(parsed) == 1 else parsed

    async def call(self, qualified: str, **args: Any) -> Any:
        if qualified not in TOOL_ALLOWLIST.get(self.agent, set()):
            record_block(self.agent, "tool_not_allowed")
            log.warning("agent.tool_blocked", extra={"agent": self.agent, "tool": qualified})
            raise GuardrailBlocked(f"Tool {qualified} is not allowed for {self.agent}")
        domain, tool = qualified.split(".", 1)
        start = time.perf_counter()
        status = "ok"
        with tracer().start_as_current_span("tool.call") as span:
            span.set_attribute("tool", qualified)
            span.set_attribute("agent", self.agent)
            try:
                return await self._invoke(domain, tool, args)
            except (ToolError, GuardrailBlocked):
                status = "error"
                raise
            except Exception as exc:
                status = "error"
                raise ToolError(f"{qualified} unavailable: {type(exc).__name__}") from exc
            finally:
                ms = round((time.perf_counter() - start) * 1000, 1)
                span.set_attribute("status", status)
                span.set_attribute("duration_ms", ms)
                M.agent_tool_calls().add(1, {"agent": self.agent, "tool": qualified, "status": status})
                self.calls.append({"tool": qualified, "status": status, "duration_ms": ms})
