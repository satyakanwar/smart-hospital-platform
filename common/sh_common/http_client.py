"""Outbound HTTP with timeouts, retry with backoff (idempotent calls only) and a circuit breaker."""
from __future__ import annotations

import logging
import time
from typing import Any

import httpx
from tenacity import AsyncRetrying, retry_if_exception_type, stop_after_attempt, wait_exponential

from .auth import service_tokens
from .config import get_settings
from .context import bearer_token_var, get_correlation_id
from .errors import AppError, DependencyTimeout, DependencyUnavailable, Forbidden, NotFound, Unauthorized

log = logging.getLogger(__name__)


class CircuitBreaker:
    def __init__(self, name: str, threshold: int, reset_s: float) -> None:
        self.name, self.threshold, self.reset_s = name, threshold, reset_s
        self.failures = 0
        self.opened_at: float | None = None

    def allow(self) -> bool:
        if self.opened_at is None:
            return True
        if time.monotonic() - self.opened_at >= self.reset_s:
            return True  # half-open: let one call through
        return False

    def success(self) -> None:
        if self.opened_at is not None:
            log.info("circuit.closed", extra={"dependency": self.name})
        self.failures, self.opened_at = 0, None

    def failure(self) -> None:
        self.failures += 1
        if self.failures >= self.threshold and self.opened_at is None:
            self.opened_at = time.monotonic()
            log.warning("circuit.opened", extra={"dependency": self.name, "error_code": "DEP_UNAVAILABLE"})
        elif self.opened_at is not None:
            self.opened_at = time.monotonic()


_clients: dict[int, httpx.AsyncClient] = {}


def _pooled_client() -> httpx.AsyncClient:
    """Keep-alive connection pool shared by all ServiceClients, one per event loop (tests run several loops)."""
    import asyncio

    key = id(asyncio.get_running_loop())
    client = _clients.get(key)
    if client is None or client.is_closed:
        client = _clients[key] = httpx.AsyncClient(limits=httpx.Limits(max_connections=100,
                                                                       max_keepalive_connections=20))
    return client


class _Transient(Exception):
    pass


class ServiceClient:
    """Client for another service's internal API. Forwards the caller's token unless as_service=True."""

    _breakers: dict[str, CircuitBreaker] = {}

    def __init__(self, name: str, base_url: str) -> None:
        s = get_settings()
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.timeout = s.http_timeout_s
        self.retries = s.http_retries
        self.breaker = self._breakers.setdefault(name, CircuitBreaker(name, s.circuit_failure_threshold,
                                                                      s.circuit_reset_s))

    async def _headers(self, as_service: bool, token: str | None) -> dict[str, str]:
        headers = {"x-correlation-id": get_correlation_id()}
        tok = token or (None if as_service else bearer_token_var.get())
        if tok is None and as_service:
            tok = await service_tokens.token()
        if tok:
            headers["authorization"] = f"Bearer {tok}"
        return headers

    async def request(self, method: str, path: str, *, json: Any = None, params: dict | None = None,
                      as_service: bool = False, token: str | None = None) -> Any:
        if not self.breaker.allow():
            raise DependencyUnavailable(f"{self.name} circuit open")
        idempotent = method.upper() in {"GET", "PUT", "DELETE", "HEAD"}
        headers = await self._headers(as_service, token)
        attempts = self.retries if idempotent else 1

        async def _call() -> httpx.Response:
            try:
                resp = await _pooled_client().request(method, f"{self.base_url}{path}", json=json, params=params,
                                                      headers=headers, timeout=self.timeout)
            except httpx.TimeoutException as exc:
                raise _Transient("timeout") from exc
            except httpx.TransportError as exc:
                raise _Transient("unavailable") from exc
            if resp.status_code in (502, 503, 504):
                raise _Transient(f"status {resp.status_code}")
            return resp

        try:
            async for attempt in AsyncRetrying(stop=stop_after_attempt(attempts), reraise=True,
                                               wait=wait_exponential(multiplier=0.2, max=2),
                                               retry=retry_if_exception_type(_Transient)):
                with attempt:
                    resp = await _call()
        except _Transient as exc:
            self.breaker.failure()
            if "timeout" in str(exc):
                raise DependencyTimeout(f"{self.name} timed out") from exc
            raise DependencyUnavailable(f"{self.name} unavailable") from exc

        self.breaker.success()
        if resp.status_code == 404:
            raise NotFound(f"{self.name}: not found")
        if resp.status_code == 401:
            raise Unauthorized(f"{self.name}: unauthorised")
        if resp.status_code == 403:
            raise Forbidden(f"{self.name}: forbidden")
        if resp.status_code >= 400:
            code = "DEP_ERROR"
            try:
                code = resp.json()["error"]["code"]
            except Exception:
                pass
            raise AppError(f"{self.name} returned {resp.status_code}", code=code, status=resp.status_code)
        return resp.json() if resp.content else None

    async def get(self, path: str, **kw: Any) -> Any:
        return await self.request("GET", path, **kw)

    async def post(self, path: str, **kw: Any) -> Any:
        return await self.request("POST", path, **kw)
