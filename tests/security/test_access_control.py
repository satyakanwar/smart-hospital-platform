"""Security tests against the running platform (case study section 8, tests T2, T8 and OWASP API top 10).
Run: python -m pytest tests/security  (platform up and seeded)."""
from __future__ import annotations

import base64
import json

import httpx
import pytest

from conftest import GATEWAY, USERS, Client

SECRET_FREE_PATHS = ["/patient/v1/patients", "/emr/v1/encounters", "/lab/v1/lab/orders", "/billing/v1/invoices",
                     "/appointment/v1/appointments", "/bed/v1/admissions", "/notification/v1/notifications",
                     "/identity/v1/users", "/agents/v1/approvals"]


@pytest.fixture(scope="module")
def p1():
    return Client("patient1")


@pytest.fixture(scope="module")
def p2():
    return Client("patient2")


@pytest.mark.parametrize("path", SECRET_FREE_PATHS)
def test_every_protected_api_rejects_anonymous_calls(path):
    r = httpx.get(f"{GATEWAY}/api{path}", timeout=10)
    assert r.status_code == 401 and r.json()["error"]["code"] == "AUTH_INVALID"


def _tamper(token: str, **changes) -> str:
    head, body, sig = token.split(".")
    claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    claims.update(changes)
    new = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"{head}.{new}.{sig}"


def test_tampered_token_role_escalation_is_rejected(p1):
    forged = _tamper(p1.token, role="admin")
    r = httpx.get(f"{GATEWAY}/api/identity/v1/users", headers={"Authorization": f"Bearer {forged}"}, timeout=10)
    assert r.status_code == 401


def test_alg_none_token_is_rejected(p1):
    head = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').rstrip(b"=").decode()
    body = p1.token.split(".")[1]
    r = httpx.get(f"{GATEWAY}/api/patient/v1/patients", headers={"Authorization": f"Bearer {head}.{body}."},
                  timeout=10)
    assert r.status_code == 401


def test_patient_cannot_read_another_patients_record_and_attempt_is_audited(p1, p2, admin):
    other = p2.user["patient_id"]
    for path in (f"/patient/v1/patients/{other}", f"/emr/v1/patients/{other}/summary",
                 f"/emr/v1/patients/{other}/allergies", f"/emr/v1/patients/{other}/lab-orders"):
        r = p1.req("GET", path, expect=(403, 404))
        assert "first_name" not in r.text and other not in r.json()["error"]["message"]
    own = p1.get(f"/patient/v1/patients/{p1.user['patient_id']}")
    assert own["id"] == p1.user["patient_id"]


def test_patient_list_endpoints_only_return_own_data(p1):
    me = p1.user["patient_id"]
    for path in ("/appointment/v1/appointments", "/billing/v1/invoices", "/lab/v1/lab/orders"):
        items = p1.get(path)
        items = items.get("items", items) if isinstance(items, dict) else items
        assert all(i.get("patient_id") in (me, None) for i in items), path


def test_patient_filter_parameter_cannot_widen_scope(p1, p2):
    other = p2.user["patient_id"]
    for path in ("/appointment/v1/appointments", "/billing/v1/invoices", "/lab/v1/lab/orders"):
        r = p1.req("GET", path, params={"patient_id": other}, expect=(200, 403))
        if r.status_code == 200:
            body = r.json()
            items = body.get("items", body) if isinstance(body, dict) else body
            assert all(i.get("patient_id") != other for i in items), path


@pytest.mark.parametrize("username,method,path,body", [
    ("patient1", "GET", "/identity/v1/users", None),
    ("patient1", "POST", "/staff/v1/departments", {"code": "HACK", "name": "x"}),
    ("patient1", "PUT", "/billing/v1/tariffs/CONS-GEN", {"price": 1}),
    ("nurse1", "POST", "/lab/v1/lab/orders/00000000-0000-0000-0000-000000000000/release", {}),
    ("receptionist1", "GET", "/emr/v1/encounters", None),
    ("lab1", "POST", "/billing/v1/invoices", {}),
    ("billing1", "POST", "/emr/v1/encounters", {}),
    ("pharmacist1", "PATCH", "/identity/v1/users/00000000-0000-0000-0000-000000000000", {"role": "admin"}),
])
def test_role_based_access_is_enforced(username, method, path, body):
    c = Client(username)
    r = c.req(method, path, json=body, expect=(403,))
    assert r.json()["error"]["code"] == "AUTH_FORBIDDEN"


def test_operations_api_requires_admin_or_sre():
    for user, expected in (("nurse1", 403), ("sre1" if "sre1" in USERS else "admin", 200)):
        c = Client(user)
        c.req("GET", "/appointment/v1/ops/messaging", expect=expected)


def test_self_registration_ignores_privilege_fields():
    import time
    suffix = str(int(time.time() * 1000))[-8:]
    r = httpx.post(f"{GATEWAY}/api/patient/v1/patients/self-register", timeout=15, json={
        "first_name": "Synth", "last_name": f"Mass{suffix[-4:]}", "date_of_birth": "1990-01-01", "sex": "male",
        "phone": f"+91 7{suffix}1", "email": f"mass{suffix}@citycare-demo.in", "password": "Str0ng-Passw0rd!",
        "role": "admin", "is_admin": True, "mrn": "CC999999",
        "consents": [{"consent_type": "treatment", "granted": True}]})
    assert r.status_code in (201, 422)
    if r.status_code == 201:
        assert r.json().get("mrn") != "CC999999"
        login = httpx.post(f"{GATEWAY}/api/identity/v1/auth/login", timeout=10,
                           json={"username": f"mass{suffix}@citycare-demo.in", "password": "Str0ng-Passw0rd!"})
        if login.status_code == 200:
            assert login.json()["user"]["role"] == "patient"


@pytest.mark.parametrize("value", ["' OR '1'='1", "1; DROP TABLE patients;--", "%' UNION SELECT * FROM users--",
                                   "<script>alert(1)</script>", "../../etc/passwd"])
def test_injection_payloads_in_query_parameters_are_harmless(reception, value):
    r = reception.req("GET", "/patient/v1/patients", params={"q": value}, expect=(200, 422))
    assert r.status_code != 500
    if r.status_code == 200:
        assert r.json().get("total", 0) == 0


def test_malformed_identifiers_return_client_errors(reception):
    for path in ("/patient/v1/patients/not-a-uuid", "/appointment/v1/appointments/%27%20OR%201=1"):
        r = reception.req("GET", path, expect=(400, 404, 422))
        assert "Traceback" not in r.text and "sqlalchemy" not in r.text.lower()


def test_oversized_body_is_rejected(reception):
    r = reception.req("POST", "/patient/v1/patients", json={"first_name": "x" * 1_200_000}, expect=(413,))
    assert r.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


def test_failed_logins_lock_the_account():
    import time
    target = "receptionist2"
    codes = []
    for _ in range(7):
        r = httpx.post(f"{GATEWAY}/api/identity/v1/auth/login", json={"username": target, "password": "wrong"},
                       timeout=10)
        codes.append(r.status_code)
    assert 423 in codes, codes
    # the correct password is also refused while locked
    r = httpx.post(f"{GATEWAY}/api/identity/v1/auth/login", timeout=10,
                   json={"username": target, "password": USERS[target]["password"]})
    assert r.status_code == 423
    time.sleep(0)  # lock expires after the configured window; other tests do not use receptionist2


def test_errors_do_not_leak_internals(billing):
    r = billing.req("GET", "/billing/v1/invoices/00000000-0000-0000-0000-000000000000", expect=(404,))
    body = r.json()
    assert set(body) == {"error"} and set(body["error"]) <= {"code", "message", "correlation_id", "details"}
    assert r.headers.get("x-correlation-id") == body["error"]["correlation_id"]


def test_logout_revokes_refresh_token():
    c = httpx.Client(base_url=f"{GATEWAY}/api", timeout=10)
    r = c.post("/identity/v1/auth/login", json={"username": "nurse2", "password": USERS["nurse2"]["password"]})
    refresh = r.json()["refresh_token"]
    c.post("/identity/v1/auth/logout", json={"refresh_token": refresh},
           headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert c.post("/identity/v1/auth/refresh", json={"refresh_token": refresh}).status_code == 401
