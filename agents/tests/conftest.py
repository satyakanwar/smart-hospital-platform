import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "agents"), str(ROOT / "agents" / "orchestrator")]
os.environ.setdefault("LLM_PROVIDER", "none")  # tests exercise the deterministic paths


from agent_common.mcp_client import ToolClient  # noqa: E402


class FakeTools(ToolClient):
    """Test double for the MCP transport only: the allow-list, tracing and metrics still run."""

    def __init__(self, agent: str, responses: dict, token: str = "test-token") -> None:
        super().__init__(agent, token)
        self.responses = responses
        self.invocations: list[tuple[str, dict]] = []

    async def _invoke(self, domain, tool, args):
        name = f"{domain}.{tool}"
        self.invocations.append((name, args))
        r = self.responses[name]
        return r(**args) if callable(r) else r


def caller(role: str, **kw):
    from agent_common.base import Caller

    return Caller(sub=kw.pop("sub", f"u-{role}"), role=role, **kw)
