import pytest
from sqlalchemy import text

from sh_common.testing import auth


@pytest.fixture(scope="module")
async def nurse(client):
    r = await client.post("/v1/users", headers=auth("admin"), json={
        "username": "nurse.asha", "password": "Correct-Horse-1", "role": "nurse", "display_name": "Nurse Asha"})
    assert r.status_code == 201, r.text
    return r.json()


async def test_health_and_ready(client):
    assert (await client.get("/health")).json()["status"] == "ok"
    r = await client.get("/ready")
    assert r.status_code == 200, r.text


async def test_jwks_published(client):
    keys = (await client.get("/.well-known/jwks.json")).json()["keys"]
    assert keys[0]["kty"] == "RSA" and keys[0]["alg"] == "RS256"


async def test_login_and_me(client, nurse):
    r = await client.post("/v1/auth/login", json={"username": "nurse.asha", "password": "Correct-Horse-1"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["user"]["role"] == "nurse" and body["refresh_token"]
    me = await client.get("/v1/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.json()["username"] == "nurse.asha"


async def test_401_without_token_and_403_with_wrong_role(client):
    assert (await client.get("/v1/users")).status_code == 401
    r = await client.get("/v1/users", headers=auth("doctor"))
    assert r.status_code == 403 and r.json()["error"]["code"] == "AUTH_FORBIDDEN"
    assert r.json()["error"]["correlation_id"]


async def test_forged_token_rejected(client):
    from sh_common.testing import make_token
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    forged = make_token("admin", private_key=other)
    r = await client.get("/v1/users", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "AUTH_INVALID"


async def test_expired_token_rejected(client):
    r = await client.get("/v1/users", headers=auth("admin", minutes=-1))
    assert r.status_code == 401


async def test_lockout_after_repeated_failures(client):
    await client.post("/v1/users", headers=auth("admin"), json={
        "username": "lock.me", "password": "Correct-Horse-1", "role": "receptionist", "display_name": "R"})
    for _ in range(5):
        r = await client.post("/v1/auth/login", json={"username": "lock.me", "password": "wrong-password"})
        assert r.status_code == 401
    r = await client.post("/v1/auth/login", json={"username": "lock.me", "password": "Correct-Horse-1"})
    assert r.status_code == 423


async def test_refresh_rotation(client, nurse):
    login = (await client.post("/v1/auth/login", json={"username": "nurse.asha",
                                                         "password": "Correct-Horse-1"})).json()
    r1 = await client.post("/v1/auth/refresh", json={"refresh_token": login["refresh_token"]})
    assert r1.status_code == 200
    reuse = await client.post("/v1/auth/refresh", json={"refresh_token": login["refresh_token"]})
    assert reuse.status_code == 401


async def test_patient_role_cannot_be_created_by_admin(client):
    r = await client.post("/v1/users", headers=auth("admin"), json={
        "username": "pat.x", "password": "Correct-Horse-1", "role": "patient", "display_name": "P"})
    assert r.status_code == 422


async def test_service_token_and_patient_account(client):
    bad = await client.post("/v1/auth/service-token", json={"client_id": "notification-service",
                                                           "client_secret": "nope"})
    assert bad.status_code == 401
    ok = await client.post("/v1/auth/service-token", json={"client_id": "notification-service",
                                                          "client_secret": "s3cret-notification-0001"})
    assert ok.status_code == 200
    svc = {"Authorization": f"Bearer {ok.json()['access_token']}"}
    r = await client.post("/v1/users/patient-account", headers=svc, json={
        "username": "patient.one", "password": "Correct-Horse-1", "display_name": "Patient One",
        "patient_id": "11111111-1111-1111-1111-111111111111"})
    assert r.status_code == 201, r.text
    # a human admin cannot call the service-only endpoint
    r = await client.post("/v1/users/patient-account", headers=auth("admin"), json={
        "username": "patient.two", "password": "Correct-Horse-1", "display_name": "P2", "patient_id": "x"})
    assert r.status_code == 403


async def test_audit_is_append_only(state):
    async with state.db.engine.begin() as conn:
        n = (await conn.execute(text("SELECT count(*) FROM audit_log WHERE action='login'"))).scalar()
        assert n >= 1
    with pytest.raises(Exception):
        async with state.db.engine.begin() as conn:
            await conn.execute(text("UPDATE audit_log SET outcome='tampered'"))
