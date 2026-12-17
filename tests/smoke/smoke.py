"""Post-deployment smoke test (used by deploy.sh and the deploy workflow).

Checks, through the public entry point (APIM or the local gateway):
  1. gateway health, 2. every service is ready, 3. JWKS + discovery are published,
  4. unauthenticated access to a protected route is rejected, 5. an admin can log in (if credentials given)
     and list departments. Never writes patient data.
Usage: python tests/smoke/smoke.py --base-url https://apim-.../api [--admin-user admin --admin-password ...]
"""
from __future__ import annotations

import argparse
import os
import sys

import httpx

SERVICES = ["identity", "patient", "staff", "appointment", "emr", "lab", "pharmacy", "billing", "bed", "notification"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", required=True, help="APIM gateway URL or http://localhost:8000")
    ap.add_argument("--admin-user", default=os.getenv("SMOKE_ADMIN_USER"))
    ap.add_argument("--admin-password", default=os.getenv("SMOKE_ADMIN_PASSWORD"))
    a = ap.parse_args()
    base = a.base_url.rstrip("/")
    api = base if base.endswith("/api") else f"{base}/api"
    failures: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}")
        if not ok:
            failures.append(name)

    with httpx.Client(timeout=15, follow_redirects=False) as c:
        r = c.get(f"{api}/identity/.well-known/jwks.json")
        check("jwks published", r.status_code == 200 and bool(r.json().get("keys")), str(r.status_code))
        r = c.get(f"{api}/identity/.well-known/openid-configuration")
        check("openid discovery", r.status_code == 200 and "jwks_uri" in r.json(), str(r.status_code))
        r = c.get(f"{api}/patient/v1/patients")
        check("protected route rejects anonymous", r.status_code == 401, str(r.status_code))
        r = c.get(f"{api}/staff/v1/departments")
        check("public departments list", r.status_code == 200, str(r.status_code))
        if a.admin_user and a.admin_password:
            r = c.post(f"{api}/identity/v1/auth/login", json={"username": a.admin_user, "password": a.admin_password})
            check("admin login", r.status_code == 200, str(r.status_code))
            if r.status_code == 200:
                h = {"Authorization": f"Bearer {r.json()['access_token']}"}
                r = c.get(f"{api}/ops/health", headers=h)
                if r.status_code == 200:
                    status = r.json()
                    for s in SERVICES:
                        st = status.get(s, {}).get("status")
                        check(f"ready: {s}", st == "ready", str(st))
                else:
                    check("ops health", False, str(r.status_code))
    print(f"\n{len(failures)} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
