"""JWT validation, role checks and patient-scope checks (defence in depth inside every service)."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Iterable

import httpx
import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import get_settings
from .context import bearer_token_var, principal_var
from .errors import Forbidden, Unauthorized
from .metrics import M

log = logging.getLogger(__name__)


class Role:
    PATIENT = "patient"
    RECEPTIONIST = "receptionist"
    DOCTOR = "doctor"
    NURSE = "nurse"
    LAB_TECH = "lab_technician"
    PHARMACIST = "pharmacist"
    BILLING = "billing_officer"
    ADMIN = "admin"
    SRE = "sre"
    SERVICE = "service"  # service-to-service (client credentials)

    STAFF = (RECEPTIONIST, DOCTOR, NURSE, LAB_TECH, PHARMACIST, BILLING, ADMIN)
    CLINICAL = (DOCTOR, NURSE)
    ALL_HUMAN = (PATIENT, *STAFF, SRE)


@dataclass(frozen=True)
class Principal:
    sub: str
    role: str
    patient_id: str | None = None
    staff_id: str | None = None
    service: str | None = None
    scopes: tuple[str, ...] = field(default_factory=tuple)
    raw_token: str | None = None

    @property
    def is_patient(self) -> bool:
        return self.role == Role.PATIENT

    @property
    def is_service(self) -> bool:
        return self.role == Role.SERVICE


_bearer = HTTPBearer(auto_error=False)
_jwks_cache: dict[str, object] = {"keys": None, "fetched": 0.0}


def _public_key_for(token: str):
    settings = get_settings()
    if settings.jwt_public_key:
        return settings.jwt_public_key.replace("\\n", "\n")
    if not settings.jwt_jwks_url:
        raise Unauthorized("Token validation is not configured", code="CONFIG_ERROR")
    header = jwt.get_unverified_header(token)
    now = time.time()
    if _jwks_cache["keys"] is None or now - float(_jwks_cache["fetched"]) > 300:
        resp = httpx.get(settings.jwt_jwks_url, timeout=settings.http_timeout_s)
        resp.raise_for_status()
        _jwks_cache["keys"] = {k["kid"]: k for k in resp.json()["keys"]}
        _jwks_cache["fetched"] = now
    jwk = _jwks_cache["keys"].get(header.get("kid"))  # type: ignore[union-attr]
    if jwk is None:
        _jwks_cache["keys"] = None
        raise Unauthorized("Unknown signing key")
    return jwt.PyJWK(jwk).key


def decode_token(token: str) -> Principal:
    settings = get_settings()
    try:
        claims = jwt.decode(
            token,
            _public_key_for(token),
            algorithms=["RS256"],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "iat", "sub", "role"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise Unauthorized("Token expired") from exc
    except jwt.PyJWTError as exc:
        raise Unauthorized("Invalid token") from exc
    return Principal(
        sub=claims["sub"],
        role=claims["role"],
        patient_id=claims.get("pid"),
        staff_id=claims.get("sid"),
        service=claims.get("svc"),
        scopes=tuple(claims.get("scp", [])),
        raw_token=token,
    )


def _deny(reason: str, request: Request | None, role: str | None = None) -> None:
    M.auth_failures().add(1, {"reason": reason, "service": get_settings().service_name})
    log.warning("access.denied", extra={"reason": reason, "user_role": role,
                                        "operation": f"{request.method} {request.url.path}" if request else None})


async def current_principal(request: Request,
                            creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> Principal:
    if creds is None or creds.scheme.lower() != "bearer":
        _deny("missing_token", request)
        raise Unauthorized("Missing bearer token")
    try:
        principal = decode_token(creds.credentials)
    except Unauthorized:
        _deny("invalid_token", request)
        raise
    principal_var.set(principal)
    bearer_token_var.set(creds.credentials)
    request.state.principal = principal
    return principal


def require_roles(*roles: str):
    """Dependency: deny by default; only the listed roles pass."""
    allowed = set(roles)

    async def _dep(request: Request, principal: Principal = Depends(current_principal)) -> Principal:
        if principal.role not in allowed:
            _deny("forbidden_role", request, principal.role)
            raise Forbidden(f"Role '{principal.role}' may not perform this action")
        return principal

    return _dep


def ensure_patient_scope(principal: Principal, patient_id: str) -> None:
    """Patients may only touch their own records. Staff access is governed by role checks."""
    if principal.role == Role.PATIENT and principal.patient_id != str(patient_id):
        M.auth_failures().add(1, {"reason": "patient_scope", "service": get_settings().service_name})
        log.warning("access.denied", extra={"reason": "patient_scope", "user_role": principal.role})
        raise Forbidden("Patients may only access their own records")


def has_role(principal: Principal, roles: Iterable[str]) -> bool:
    return principal.role in set(roles)


class ServiceTokenProvider:
    """Client-credentials token for service-to-service calls made outside a user request (event handlers)."""

    def __init__(self) -> None:
        self._token: str | None = None
        self._expires = 0.0

    async def token(self) -> str:
        if self._token and time.time() < self._expires - 30:
            return self._token
        s = get_settings()
        if not (s.service_client_id and s.service_client_secret):
            raise Unauthorized("Service credentials not configured", code="CONFIG_ERROR")
        async with httpx.AsyncClient(timeout=s.http_timeout_s) as client:
            resp = await client.post(f"{s.identity_url}/v1/auth/service-token",
                                     json={"client_id": s.service_client_id,
                                           "client_secret": s.service_client_secret})
        resp.raise_for_status()
        body = resp.json()
        self._token = body["access_token"]
        self._expires = time.time() + body.get("expires_in", 300)
        return self._token


service_tokens = ServiceTokenProvider()
