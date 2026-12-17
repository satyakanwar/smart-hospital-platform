
from sh_common.testing import configure_env, make_token

configure_env("api-gateway", "postgresql+asyncpg://postgres:postgres@localhost:5432/postgres", None,
              RATE_LIMIT_PER_MINUTE="5")

import httpx  # noqa: E402
import pytest  # noqa: E402

from app.main import app, bucket  # noqa: E402


@pytest.fixture(scope="module")
async def client():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw") as c:
            yield c


async def test_rejects_missing_token(client):
    r = await client.get("/api/patient/v1/patients")
    assert r.status_code == 401 and r.json()["error"]["code"] == "AUTH_INVALID"
    assert r.headers["x-correlation-id"]


async def test_rejects_forged_token(client):
    r = await client.get("/api/patient/v1/patients", headers={"Authorization": "Bearer abc.def.ghi"})
    assert r.status_code == 401


async def test_unknown_api(client):
    r = await client.get("/api/unknown/x", headers={"Authorization": f"Bearer {make_token('admin')}"})
    assert r.status_code == 404


async def test_ops_requires_admin_or_sre(client):
    r = await client.get("/api/lab/v1/ops/messaging", headers={"Authorization": f"Bearer {make_token('doctor')}"})
    assert r.status_code == 403


async def test_upstream_down_returns_503(client, monkeypatch):
    from app import main
    main._client = None
    monkeypatch.setattr(main.settings, "billing_url", "http://127.0.0.1:9")  # nothing listens on the discard port
    r = await client.get("/api/billing/v1/invoices", headers={"Authorization": f"Bearer {make_token('admin')}"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "DEP_UNAVAILABLE"


async def test_rate_limit(client):
    bucket.state.clear()
    tok = {"Authorization": f"Bearer {make_token('doctor', sub='rate-test')}"}
    codes = [(await client.get("/api/lab/v1/ops/x", headers=tok)).status_code for _ in range(8)]
    assert 429 in codes


async def test_ops_health_requires_admin(client):
    assert (await client.get("/api/ops/health")).status_code == 401
    r = await client.get("/api/ops/health", headers={"Authorization": f"Bearer {make_token('doctor')}"})
    assert r.status_code == 403


async def test_correlation_id_header_is_not_duplicated(client, monkeypatch):
    import httpx

    from app import main

    class Upstream:
        def __init__(self, *a, **k): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def request(self, *a, headers=None, **k):
            return httpx.Response(200, json={}, headers={"x-correlation-id": headers["x-correlation-id"]})

    monkeypatch.setattr(main, "_upstream", lambda: Upstream())
    r = await client.get("/api/billing/v1/invoices", headers={"Authorization": f"Bearer {make_token('admin')}",
                                                               "x-correlation-id": "c-test-dup"})
    assert r.headers.get_list("x-correlation-id") == ["c-test-dup"]


async def test_public_routes_rate_limit_signed_in_users_separately(client, monkeypatch):
    from app.main import bucket
    bucket.state.clear()
    seen = []
    real = bucket.allow
    monkeypatch.setattr(bucket, "allow", lambda key: seen.append(key) or real(key))
    await client.get("/api/staff/v1/departments", headers={"Authorization": f"Bearer {make_token('patient', sub='u-42')}"})
    await client.get("/api/staff/v1/departments")
    assert seen[0] == "u-42" and seen[1] != "u-42"
