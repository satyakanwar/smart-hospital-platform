"""Password hashing (argon2), token signing (RS256) and JWKS publication."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, VerifyMismatchError
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import settings
from .models import SigningKey

_hasher = PasswordHasher()
_state: dict[str, str] = {}


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(hashed: str, password: str) -> bool:
    try:
        return _hasher.verify(hashed, password)
    except (VerifyMismatchError, VerificationError):
        return False


# A fixed dummy hash so unknown usernames take the same time as wrong passwords.
DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


async def load_signing_key(session: AsyncSession) -> None:
    if settings.jwt_private_key:
        _state["private"] = settings.jwt_private_key.replace("\\n", "\n")
        _state["kid"] = settings.jwt_key_id
        return
    if settings.environment not in {"local", "test"}:
        raise RuntimeError("CONFIG_ERROR: JWT_PRIVATE_KEY must come from Key Vault outside local/test")
    row = (await session.execute(select(SigningKey).order_by(SigningKey.created_at.desc()))).scalars().first()
    if row is None:
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
        row = SigningKey(kid=f"local-{uuid.uuid4().hex[:8]}", private_pem=pem)
        session.add(row)
        await session.commit()
    _state["private"] = row.private_pem
    _state["kid"] = row.kid


def public_pem() -> str:
    key = serialization.load_pem_private_key(_state["private"].encode(), password=None)
    return key.public_key().public_bytes(serialization.Encoding.PEM,
                                         serialization.PublicFormat.SubjectPublicKeyInfo).decode()


def jwks() -> dict:
    key = serialization.load_pem_private_key(_state["private"].encode(), password=None)
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    jwk.update({"kid": _state["kid"], "use": "sig", "alg": "RS256"})
    return {"keys": [jwk]}


def issue_access_token(*, sub: str, role: str, patient_id: str | None = None, staff_id: str | None = None,
                       service: str | None = None, minutes: int | None = None) -> tuple[str, int]:
    now = datetime.now(timezone.utc)
    ttl = minutes or settings.access_token_minutes
    claims = {"sub": sub, "role": role, "iat": now, "nbf": now, "exp": now + timedelta(minutes=ttl),
              "iss": settings.jwt_issuer, "aud": settings.jwt_audience, "jti": uuid.uuid4().hex}
    if patient_id:
        claims["pid"] = patient_id
    if staff_id:
        claims["sid"] = staff_id
    if service:
        claims["svc"] = service
    token = jwt.encode(claims, _state["private"], algorithm="RS256", headers={"kid": _state["kid"]})
    return token, ttl * 60


def new_refresh_token() -> tuple[str, str, datetime]:
    raw = secrets.token_urlsafe(48)
    return raw, sha256(raw), datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_days)


def service_clients() -> dict[str, str]:
    out = {}
    for pair in filter(None, settings.service_clients.split(";")):
        cid, _, secret = pair.partition("=")
        out[cid.strip()] = secret.strip()
    return out


def check_client(client_id: str, secret: str) -> bool:
    expected = service_clients().get(client_id)
    return bool(expected) and hmac.compare_digest(expected, secret)
