"""Local API gateway. Mirrors the Azure API Management policies in infra/apim/policies:
JWT validation, per-caller rate limiting, request-size limit, correlation id, CORS, routing."""
from __future__ import annotations

import logging
import time
from collections import defaultdict

import httpx
from fastapi import Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import Field

from sh_common.app import create_app
from sh_common.auth import decode_token
from sh_common.config import BaseServiceSettings
from sh_common.context import get_correlation_id
from sh_common.errors import Unauthorized
from sh_common.metrics import M

log = logging.getLogger(__name__)


class Settings(BaseServiceSettings):
    service_name: str = "api-gateway"
    messaging_backend: str = "none"
    uses_database: bool = False
    identity_url: str = "http://localhost:8001"
    patient_url: str = "http://localhost:8002"
    staff_url: str = "http://localhost:8003"
    appointment_url: str = "http://localhost:8004"
    emr_url: str = "http://localhost:8005"
    lab_url: str = "http://localhost:8006"
    pharmacy_url: str = "http://localhost:8007"
    billing_url: str = "http://localhost:8008"
    bed_url: str = "http://localhost:8009"
    notification_url: str = "http://localhost:8010"
    orchestrator_url: str = "http://localhost:8100"
    rate_limit_per_minute: int = 300
    max_body_bytes: int = 1_048_576
    cors_origins: str = "http://localhost:5173,http://localhost:8080"
    upstream_timeout_s: float = 30.0
    ops_token_roles: list[str] = Field(default_factory=lambda: ["admin", "sre"])


settings = Settings()

ROUTES = {
    "identity": "identity_url", "patient": "patient_url", "staff": "staff_url",
    "appointment": "appointment_url", "emr": "emr_url", "lab": "lab_url", "pharmacy": "pharmacy_url",
    "billing": "billing_url", "bed": "bed_url", "notification": "notification_url",
    "agents": "orchestrator_url",
}

# (service, method, path prefix) that do not need a token
PUBLIC = [
    ("identity", "POST", "/v1/auth/login"), ("identity", "POST", "/v1/auth/refresh"),
    ("identity", "POST", "/v1/auth/logout"), ("identity", "GET", "/.well-known/"),
    ("patient", "POST", "/v1/patients/self-register"),
    ("staff", "GET", "/v1/departments"),
]

HOP_HEADERS = {"connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade", "host",
               "content-length", "proxy-authorization", "proxy-authenticate"}


class TokenBucket:
    def __init__(self, per_minute: int) -> None:
        self.rate = per_minute / 60.0
        self.capacity = per_minute
        self.state: dict[str, tuple[float, float]] = defaultdict(lambda: (float(per_minute), time.monotonic()))

    def allow(self, key: str) -> bool:
        tokens, last = self.state[key]
        now = time.monotonic()
        tokens = min(self.capacity, tokens + (now - last) * self.rate)
        if tokens < 1:
            self.state[key] = (tokens, now)
            return False
        self.state[key] = (tokens - 1, now)
        return True


bucket = TokenBucket(settings.rate_limit_per_minute)


_client: httpx.AsyncClient | None = None


def _upstream() -> httpx.AsyncClient:
    """One pooled client for all upstream calls (keep-alive), instead of a new connection per request."""
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(timeout=settings.upstream_timeout_s,
                                    limits=httpx.Limits(max_connections=200, max_keepalive_connections=50))
    return _client


def _err(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message,
                                                              "correlation_id": get_correlation_id()}})


async def _upstreams_ready(app) -> None:
    async with httpx.AsyncClient(timeout=2) as c:
        r = await c.get(f"{settings.identity_url}/health")
        r.raise_for_status()


app = create_app(settings=settings, title="CityCare API Gateway (local)",
                 description="Local stand-in for Azure API Management.", db=None, routers=[],
                 ready_checks=[_upstreams_ready])
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins.split(","), allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"], expose_headers=["x-correlation-id"])


@app.get("/gateway/routes")
async def routes() -> dict:
    return {name: getattr(settings, attr) for name, attr in ROUTES.items()}


@app.get("/api/ops/health")
async def ops_health(request: Request) -> Response:
    """Readiness of every upstream (admin or SRE). Used by the smoke test and the status page."""
    authz = request.headers.get("authorization", "")
    try:
        principal = decode_token(authz.split(" ", 1)[1]) if authz.lower().startswith("bearer ") else None
    except Unauthorized:
        principal = None
    if principal is None:
        return _err(401, "AUTH_INVALID", "Missing or invalid bearer token")
    if principal.role not in settings.ops_token_roles:
        return _err(403, "AUTH_FORBIDDEN", "Operations API requires admin or SRE")
    out: dict[str, dict] = {}
    async with httpx.AsyncClient(timeout=3) as client:
        for name, attr in ROUTES.items():
            started = time.perf_counter()
            try:
                r = await client.get(getattr(settings, attr) + "/ready")
                out[name] = {"status": "ready" if r.status_code == 200 else "not_ready", "http": r.status_code}
            except httpx.HTTPError as exc:
                out[name] = {"status": "unreachable", "error": type(exc).__name__}
            out[name]["latency_ms"] = round((time.perf_counter() - started) * 1000, 1)
    return JSONResponse(out)


@app.api_route("/api/{service}/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def proxy(service: str, path: str, request: Request) -> Response:
    if service not in ROUTES:
        return _err(404, "NOT_FOUND", "Unknown API")
    upstream_path = "/" + path
    method = request.method.upper()
    body = await request.body()
    if len(body) > settings.max_body_bytes:
        return _err(413, "PAYLOAD_TOO_LARGE", "Request body too large")

    is_public = any(s == service and m == method and upstream_path.startswith(p) for s, m, p in PUBLIC)
    caller_key = request.client.host if request.client else "anonymous"
    role = None
    if is_public:
        # Signed-in users on public routes get their own bucket, so many users behind one address (hospital
        # Wi-Fi, a NAT) do not share the anonymous per-IP limit. An invalid token just falls back to the IP.
        authz = request.headers.get("authorization", "")
        if authz.lower().startswith("bearer "):
            try:
                caller_key = decode_token(authz.split(" ", 1)[1]).sub
            except Unauthorized:
                pass
    if not is_public:
        authz = request.headers.get("authorization", "")
        if not authz.lower().startswith("bearer "):
            M.auth_failures().add(1, {"reason": "missing_token", "service": settings.service_name})
            log.warning("access.denied", extra={"reason": "missing_token", "operation": f"{method} /{service}"})
            return _err(401, "AUTH_INVALID", "Missing bearer token")
        try:
            principal = decode_token(authz.split(" ", 1)[1])
        except Unauthorized as exc:
            M.auth_failures().add(1, {"reason": "invalid_token", "service": settings.service_name})
            log.warning("access.denied", extra={"reason": "invalid_token", "operation": f"{method} /{service}"})
            return _err(401, "AUTH_INVALID", exc.message)
        caller_key, role = principal.sub, principal.role
    if not bucket.allow(caller_key):
        log.warning("gateway.rate_limited", extra={"user_role": role, "operation": f"{method} /{service}"})
        return _err(429, "RATE_LIMITED", "Too many requests")
    if upstream_path.startswith("/v1/ops") and role not in settings.ops_token_roles:
        return _err(403, "AUTH_FORBIDDEN", "Operations API requires admin or SRE")

    headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP_HEADERS}
    headers["x-correlation-id"] = get_correlation_id()
    headers["x-forwarded-for"] = request.client.host if request.client else ""
    headers["x-forwarded-base"] = f"{str(request.base_url).rstrip('/')}/api/{service}"
    url = getattr(settings, ROUTES[service]) + upstream_path
    try:
        resp = await _upstream().request(method, url, params=request.query_params, content=body, headers=headers)
    except httpx.TimeoutException:
        return _err(504, "DEP_TIMEOUT", f"{service} timed out")
    except httpx.TransportError:
        return _err(503, "DEP_UNAVAILABLE", f"{service} unavailable")
    # The gateway's own middleware sets x-correlation-id (same value); passing the upstream copy duplicates it.
    out_headers = {k: v for k, v in resp.headers.items() if k.lower() not in HOP_HEADERS | {"x-correlation-id"}}
    return Response(content=resp.content, status_code=resp.status_code, headers=out_headers)
