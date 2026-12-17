"""Pseudonymisation and masking helpers (case study sections 6.1 and 7.12)."""
from __future__ import annotations

import hashlib
import hmac
import re

from .config import get_settings


def patient_ref(patient_id: str | None) -> str | None:
    """Keyed hash used in events, logs and traces instead of any patient identifier."""
    if not patient_id:
        return None
    key = (get_settings().patient_ref_hmac_key or "").encode()
    digest = hmac.new(key, str(patient_id).encode(), hashlib.sha256).hexdigest()
    return f"p_{digest[:12]}"


def mask_phone(phone: str | None) -> str | None:
    if not phone:
        return phone
    digits = re.sub(r"\D", "", phone)
    return f"{'*' * max(len(digits) - 4, 0)}{digits[-4:]}"


def mask_email(email: str | None) -> str | None:
    if not email or "@" not in email:
        return email
    local, domain = email.split("@", 1)
    return f"{local[:1]}***@{domain}"


def mask_name(name: str | None) -> str | None:
    if not name:
        return name
    return " ".join(part[:1] + "." for part in name.split())


_PHONE_RE = re.compile(r"(?<!\d)(\+?\d[\d\s-]{8,}\d)(?!\d)")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def scrub_text(text: str) -> str:
    """Replace phone numbers and e-mail addresses in free text before it leaves the service."""
    text = _EMAIL_RE.sub("[email]", text)
    return _PHONE_RE.sub("[phone]", text)
