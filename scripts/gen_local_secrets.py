"""Write a complete .env for Docker Compose with freshly generated random secrets.

    python scripts/gen_local_secrets.py --out .env

Values come from `secrets` (CSPRNG); nothing is hard-coded. Non-secret settings are copied from .env.example.
"""
from __future__ import annotations

import secrets
from pathlib import Path

EXAMPLE = Path(__file__).resolve().parents[1] / ".env.example"
GENERATED = {"POSTGRES_PASSWORD", "SERVICE_DB_PASSWORD", "PATIENT_REF_HMAC_KEY", "ADMIN_PASSWORD",
             "SECRET_NOTIFICATION", "SECRET_PHARMACY", "SECRET_BILLING", "SECRET_PATIENT", "SECRET_AGENT",
             "GRAFANA_ADMIN_PASSWORD"}


def render() -> str:
    lines = []
    for line in EXAMPLE.read_text().splitlines():
        key = line.split("=", 1)[0]
        if key in GENERATED:
            value = secrets.token_urlsafe(32 if key == "PATIENT_REF_HMAC_KEY" else 20)
            lines.append(f"{key}={'Adm-' + value if key == 'ADMIN_PASSWORD' else value}")
        else:
            lines.append(line)
    return "\n".join(lines) + "\n"


def main() -> None:
    import sys

    if "--out" in sys.argv:  # writes UTF-8 (PowerShell's ">" would write UTF-16, which Compose cannot read)
        target = Path(sys.argv[sys.argv.index("--out") + 1])
        if target.exists() and "--force" not in sys.argv:
            raise SystemExit(f"{target} exists; pass --force to replace it (existing data volumes keep old passwords)")
        target.write_text(render(), encoding="utf-8")
        print(f"wrote {target}")
    else:
        sys.stdout.write(render())


if __name__ == "__main__":
    main()
