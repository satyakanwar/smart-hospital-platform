"""Service factory: every service gets the same middleware, health checks, telemetry and workers."""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from typing import Annotated, AsyncIterator, Awaitable, Callable, Iterable

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .auth import Principal, Role, require_roles
from .config import BaseServiceSettings, set_settings
from .context import correlation_id_var, new_correlation_id, principal_var
from .db import Database
from .errors import install_error_handlers
from .logging import setup_logging
from .messaging import EventConsumer, Handler, OutboxRelay, create_broker
from .telemetry import setup_telemetry

log = logging.getLogger(__name__)


class CorrelationIdMiddleware:
    """Reads x-correlation-id (or creates one), stores it for logs/spans/outgoing calls, logs each request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        cid = headers.get("x-correlation-id") or new_correlation_id()
        correlation_id_var.set(cid[:64])
        principal_var.set(None)
        start = time.perf_counter()
        status = {"code": 500}

        async def _send(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                message.setdefault("headers", [])
                message["headers"].append((b"x-correlation-id", cid.encode()))
            await send(message)

        try:
            await self.app(scope, receive, _send)
        finally:
            path = scope.get("path", "")
            if path not in ("/health", "/ready"):
                route = scope.get("route")
                principal = principal_var.get()
                log.info("http.request", extra={
                    "operation": f"{scope.get('method')} {getattr(route, 'path', path)}",
                    "status": status["code"], "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                    "user_role": getattr(principal, "role", None)})


ReadyCheck = Callable[[FastAPI], Awaitable[None]]
OpsUser = Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.SRE))]


def create_app(*, settings: BaseServiceSettings, title: str, description: str, db: Database | None,
               routers: Iterable[APIRouter], consumer_handlers: dict[str, Handler] | None = None,
               ready_checks: Iterable[ReadyCheck] = (), on_startup: Iterable[Callable[[FastAPI], Awaitable[None]]] = (),
               background_tasks: Iterable[Callable[[FastAPI, asyncio.Event], Awaitable[None]]] = (),
               version: str = "1.0.0") -> FastAPI:
    set_settings(settings)
    setup_logging(settings.service_name, settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = settings
        app.state.db = db
        app.state.broker = create_broker()
        app.state.stop = asyncio.Event()
        # db is None for stateless components (the gateway): no outbox relay, no consumer.
        app.state.relay = OutboxRelay(db.sessionmaker, app.state.broker) if db else None
        app.state.consumer = (EventConsumer(db.sessionmaker, app.state.broker, settings.service_name,
                                            consumer_handlers) if consumer_handlers and db else None)
        for hook in on_startup:
            await hook(app)
        tasks: list[asyncio.Task] = []
        from .db import Base

        if settings.run_background_workers and settings.messaging_backend != "none":
            if db and "outbox" in Base.metadata.tables:  # only services that publish events run the relay
                tasks.append(asyncio.create_task(app.state.relay.run(app.state.stop,
                                                                     settings.outbox_poll_interval_s)))
            if app.state.consumer:
                tasks.append(asyncio.create_task(app.state.consumer.run(app.state.stop)))
        if settings.run_background_workers:
            for bg in background_tasks:
                tasks.append(asyncio.create_task(bg(app, app.state.stop)))
        log.info("service.started", extra={"version": version, "environment": settings.environment})
        try:
            yield
        finally:
            app.state.stop.set()
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await app.state.broker.close()
            if db:
                await db.dispose()

    app = FastAPI(title=title, description=description, version=version, lifespan=lifespan,
                  docs_url="/docs", openapi_url="/openapi.json")
    app.add_middleware(CorrelationIdMiddleware)
    install_error_handlers(app)
    setup_telemetry(settings.service_name, app=app, engine=db.engine if db else None)

    @app.get("/health", tags=["health"])
    async def health() -> dict:
        return {"status": "ok", "service": settings.service_name}

    @app.get("/ready", tags=["health"])
    async def ready(request: Request):
        checks: dict[str, str] = {}
        ok = True
        base = [("database", lambda a: a.state.db.ping())] if db else []
        for name, fn in [*base, ("messaging", lambda a: a.state.broker.ping()),
                         *[(getattr(c, "__name__", "dependency"), c) for c in ready_checks]]:
            try:
                await asyncio.wait_for(fn(request.app), timeout=3)
                checks[name] = "ok"
            except Exception as exc:
                ok = False
                checks[name] = f"failed: {type(exc).__name__}"
        return JSONResponse(status_code=200 if ok else 503,
                            content={"status": "ready" if ok else "not_ready", "checks": checks})

    ops = APIRouter(prefix="/v1/ops", tags=["operations"])

    @ops.get("/messaging")
    async def messaging_stats(request: Request, _: OpsUser) -> dict:
        broker = request.app.state.broker
        relay = request.app.state.relay
        return {"outbox_backlog": await relay.backlog() if relay else 0,
                "subscriptions": await broker.stats(settings.service_name)}

    @ops.get("/dead-letters")
    async def dead_letters(request: Request, _: OpsUser) -> list[dict]:
        return await request.app.state.broker.list_dead_letters(settings.service_name)

    @ops.post("/dead-letters/{message_id}/redrive")
    async def redrive(message_id: str, request: Request, _: OpsUser) -> dict:
        ok = await request.app.state.broker.redrive(settings.service_name, message_id)
        log.info("event.redrive", extra={"event_id": message_id, "outcome": ok})
        return {"redriven": ok}

    app.include_router(ops)
    for r in routers:
        app.include_router(r)
    return app


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.db.sessionmaker() as session:
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]
