"""Pseudonymisation, masking, token validation and log redaction (case study 6.1, 6.6, 7.12)."""
import io
import json
import logging

import jwt
import pytest

from sh_common import logging as shlog
from sh_common.auth import decode_token
from sh_common.errors import Unauthorized
from sh_common.privacy import mask_email, mask_name, mask_phone, patient_ref, scrub_text
from sh_common.testing import make_token


def test_patient_ref_is_keyed_stable_and_not_reversible(settings):
    a = patient_ref("PAT-000123")
    assert a == patient_ref("PAT-000123") and a.startswith("p_") and "000123" not in a
    settings.patient_ref_hmac_key = "another-key"
    assert patient_ref("PAT-000123") != a  # a different key gives unlinkable references
    assert patient_ref(None) is None


@pytest.mark.parametrize("fn,value,expected", [
    (mask_phone, "+91 98450 12345", "********2345"),
    (mask_email, "asha.rao@citycare-demo.in", "a***@citycare-demo.in"),
    (mask_name, "Asha Rao", "A. R."),
])
def test_masking(fn, value, expected):
    assert fn(value).endswith(expected) if fn is mask_phone else fn(value) == expected


def test_scrub_text_removes_contacts():
    out = scrub_text("Call +91 98450 12345 or mail asha.rao@citycare-demo.in about the slot")
    assert "98450" not in out and "asha.rao" not in out and "[phone]" in out and "[email]" in out


def test_valid_token_decodes_to_principal():
    p = decode_token(make_token("doctor", sub="u-1", staff_id="S-1"))
    assert (p.sub, p.role, p.staff_id) == ("u-1", "doctor", "S-1")


@pytest.mark.parametrize("token_kw", [
    {"minutes": -1},                       # expired
    {"audience": "someone-else"},          # wrong audience
    {"issuer": "evil-issuer"},             # wrong issuer
])
def test_rejected_tokens(token_kw):
    with pytest.raises(Unauthorized):
        decode_token(make_token("admin", **token_kw))


def test_token_signed_with_other_key_is_rejected():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    with pytest.raises(Unauthorized):
        decode_token(make_token("admin", private_key=other))


def test_alg_none_token_is_rejected():
    forged = jwt.encode({"sub": "x", "role": "admin", "iat": 1, "exp": 9999999999,
                         "iss": "citycare-identity", "aud": "citycare-platform"}, key=None, algorithm="none")
    with pytest.raises(Unauthorized):
        decode_token(forged)


def test_log_redaction_blocks_pii_keys():
    shlog.setup_logging("redaction-test", "INFO")
    buf = io.StringIO()
    root = logging.getLogger()
    handler = root.handlers[0]
    old = handler.stream
    handler.stream = buf
    try:
        logging.getLogger("t").info("patient.updated", extra={
            "phone": "+91 98450 12345", "email": "x@citycare-demo.in", "password": "hunter2",
            "patient_ref": "p_abc", "outcome": "success"})
    finally:
        handler.stream = old
    rec = json.loads(buf.getvalue().strip().splitlines()[-1])
    assert rec["phone"] == rec["email"] == rec["password"] == "[redacted]"
    assert rec["patient_ref"] == "p_abc" and rec["event"] == "patient.updated" and rec["service"] == "redaction-test"


def test_deployed_environments_refuse_development_defaults(monkeypatch):
    from sh_common.config import BaseServiceSettings
    from sh_common.testing import keypair
    for k in ("DATABASE_URL", "BROKER_DATABASE_URL", "MESSAGING_BACKEND"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(ValueError, match="DATABASE_URL"):
        BaseServiceSettings(environment="dev", patient_ref_hmac_key="k", jwt_public_key=keypair()[1])
    ok = BaseServiceSettings(environment="dev", patient_ref_hmac_key="k", jwt_public_key=keypair()[1],
                             database_url="postgresql+asyncpg://svc:x@db:5432/x", messaging_backend="servicebus")
    assert ok.environment == "dev"
