"""MCP tool host: one MCP server per domain, mounted at /mcp/<domain>/mcp (streamable HTTP)."""
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI

from sh_common.config import BaseServiceSettings, set_settings
from sh_common.logging import setup_logging
from sh_common.telemetry import setup_telemetry

from .tools import SERVERS


class Settings(BaseServiceSettings):
    service_name: str = "mcp-tools"
    messaging_backend: str = "none"


settings = Settings()
set_settings(settings)
setup_logging(settings.service_name, settings.log_level)
_apps = {d: s.streamable_http_app(streamable_http_path="/mcp", stateless_http=True, json_response=True)
         for d, s in SERVERS.items()}


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with AsyncExitStack() as stack:
        for server in SERVERS.values():
            await stack.enter_async_context(server.session_manager.run())
        yield


app = FastAPI(title="CityCare MCP tools", lifespan=lifespan)
setup_telemetry(settings.service_name, app=app)
for domain, sub in _apps.items():
    app.mount(f"/mcp/{domain}", sub)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": settings.service_name}


@app.get("/ready")
async def ready() -> dict:
    return {"status": "ready", "servers": sorted(SERVERS)}


@app.get("/tools")
async def tools() -> dict:
    return {d: [t.name for t in await s.list_tools()] for d, s in SERVERS.items()}
