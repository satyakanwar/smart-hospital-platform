"""Sign-in, token refresh, service tokens and JWKS."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from sh_common.app import SessionDep
from sh_common.audit import audit
from sh_common.auth import Principal, Role, current_principal
from sh_common.errors import AppError, NotFound, Unauthorized
from sh_common.metrics import M

from .. import security
from ..config import settings
from ..models import RefreshToken, User
from ..schemas import LoginRequest, RefreshRequest, ServiceTokenRequest, TokenResponse, UserOut

log = logging.getLogger(__name__)
router = APIRouter(tags=["auth"])


def _fail(reason: str) -> None:
    M.auth_failures().add(1, {"reason": reason, "service": settings.service_name})


@router.get("/.well-known/jwks.json")
async def jwks() -> dict:
    return security.jwks()


@router.get("/.well-known/openid-configuration")
async def openid_configuration(request: Request) -> dict:
    """Minimal discovery document so API Management's validate-jwt can find the signing keys."""
    base = str(request.headers.get("x-forwarded-base") or request.base_url).rstrip("/")
    return {"issuer": settings.jwt_issuer, "jwks_uri": f"{base}/.well-known/jwks.json",
            "id_token_signing_alg_values_supported": ["RS256"]}


@router.post("/v1/auth/login", response_model=TokenResponse)
async def login(body: LoginRequest, request: Request, session: SessionDep) -> TokenResponse:
    now = datetime.now(timezone.utc)
    user = (await session.execute(select(User).where(User.username == body.username.lower()))).scalar_one_or_none()
    ip = request.client.host if request.client else None
    if user is None:
        security.verify_password(security.DUMMY_HASH, body.password)  # equalise timing
        _fail("unknown_user")
        log.warning("auth.login_failed", extra={"reason": "invalid_credentials"})
        raise Unauthorized("Invalid username or password")
    principal = Principal(sub=user.id, role=user.role)
    if not user.active:
        _fail("inactive")
        audit(session, principal, "login", "user", user.id, outcome="denied", source_ip=ip, purpose="inactive")
        await session.commit()
        raise Unauthorized("Account is disabled")
    if user.locked_until and user.locked_until > now:
        _fail("locked")
        audit(session, principal, "login", "user", user.id, outcome="denied", source_ip=ip, purpose="locked")
        await session.commit()
        raise AppError("Account temporarily locked", code="AUTH_LOCKED", status=423)
    if not security.verify_password(user.password_hash, body.password):
        user.failed_attempts += 1
        if user.failed_attempts >= settings.max_failed_logins:
            user.locked_until = now + timedelta(minutes=settings.lockout_minutes)
            user.failed_attempts = 0
            log.warning("auth.account_locked", extra={"user_role": user.role})
        _fail("bad_password")
        audit(session, principal, "login", "user", user.id, outcome="denied", source_ip=ip, purpose="bad_password")
        await session.commit()
        raise Unauthorized("Invalid username or password")

    user.failed_attempts = 0
    user.locked_until = None
    user.last_login_at = now
    access, ttl = security.issue_access_token(sub=user.id, role=user.role, patient_id=user.patient_id,
                                              staff_id=user.staff_id)
    raw, hashed, expires = security.new_refresh_token()
    session.add(RefreshToken(user_id=user.id, token_hash=hashed, expires_at=expires))
    audit(session, principal, "login", "user", user.id, source_ip=ip)
    await session.commit()
    log.info("auth.login", extra={"user_role": user.role})
    return TokenResponse(access_token=access, refresh_token=raw, expires_in=ttl, user=UserOut.model_validate(user))


@router.post("/v1/auth/refresh", response_model=TokenResponse)
async def refresh(body: RefreshRequest, session: SessionDep) -> TokenResponse:
    row = (await session.execute(select(RefreshToken).where(
        RefreshToken.token_hash == security.sha256(body.refresh_token)).with_for_update())).scalar_one_or_none()
    if row is None or row.revoked or row.expires_at < datetime.now(timezone.utc):
        _fail("bad_refresh")
        raise Unauthorized("Refresh token invalid or expired")
    user = await session.get(User, row.user_id)
    if user is None or not user.active:
        raise Unauthorized("Account is disabled")
    row.revoked = True  # rotation: each refresh token is single-use
    raw, hashed, expires = security.new_refresh_token()
    session.add(RefreshToken(user_id=user.id, token_hash=hashed, expires_at=expires))
    access, ttl = security.issue_access_token(sub=user.id, role=user.role, patient_id=user.patient_id,
                                              staff_id=user.staff_id)
    await session.commit()
    return TokenResponse(access_token=access, refresh_token=raw, expires_in=ttl, user=UserOut.model_validate(user))


@router.post("/v1/auth/logout", status_code=204)
async def logout(body: RefreshRequest, session: SessionDep) -> None:
    row = (await session.execute(select(RefreshToken).where(
        RefreshToken.token_hash == security.sha256(body.refresh_token)))).scalar_one_or_none()
    if row:
        row.revoked = True
        await session.commit()


@router.post("/v1/auth/service-token", response_model=TokenResponse)
async def service_token(body: ServiceTokenRequest) -> TokenResponse:
    if not security.check_client(body.client_id, body.client_secret):
        _fail("bad_client")
        log.warning("auth.service_token_denied", extra={"client_id": body.client_id})
        raise Unauthorized("Invalid client credentials")
    token, ttl = security.issue_access_token(sub=f"svc:{body.client_id}", role=Role.SERVICE,
                                             service=body.client_id, minutes=10)
    return TokenResponse(access_token=token, expires_in=ttl)


@router.get("/v1/auth/me", response_model=UserOut)
async def me(principal: Annotated[Principal, Depends(current_principal)], session: SessionDep) -> UserOut:
    user = await session.get(User, principal.sub)
    if user is None:
        raise NotFound("User not found")
    return UserOut.model_validate(user)
