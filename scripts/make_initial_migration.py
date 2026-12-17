"""Generate a service's initial Alembic migration against a scratch database.

Usage: python scripts/make_initial_migration.py <service-dir>
Requires a local PostgreSQL (TEST_PG_ADMIN_URL). Adds the audit_log immutability trigger.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "common"))
from sh_common.testing import recreate_database  # noqa: E402

TRIGGER = '''
    op.execute("""
CREATE OR REPLACE FUNCTION audit_log_immutable() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION 'audit_log is append-only'; END; $$ LANGUAGE plpgsql;
""")
    op.execute("""
CREATE TRIGGER trg_audit_log_immutable BEFORE UPDATE OR DELETE ON audit_log
FOR EACH ROW EXECUTE FUNCTION audit_log_immutable();
""")
'''


def main(service: str) -> None:
    sdir = ROOT / service if "/" in service else ROOT / "services" / service
    versions = sdir / "migrations" / "versions"
    for f in versions.glob("*.py"):
        f.unlink()
    url = recreate_database(f"scratch_{service.replace('/', '_')}")
    env = {**os.environ, "DATABASE_URL": url, "PYTHONPATH": os.pathsep.join([str(sdir), str(ROOT / 'agents')])}
    subprocess.run([sys.executable, "-m", "alembic", "revision", "--autogenerate", "-m", "initial schema",
                    "--rev-id", "0001"], cwd=sdir, env=env, check=True, capture_output=True)
    path = next(versions.glob("0001_*.py"))
    text = path.read_text()
    marker = "    # ### end Alembic commands ###"
    first = text.index(marker)
    text = text[:first] + marker + "\n" + TRIGGER + text[first + len(marker) + 1:]
    text = text.replace("def downgrade() -> None:\n",
                        "def downgrade() -> None:\n    op.execute(\"DROP TRIGGER IF EXISTS trg_audit_log_immutable ON audit_log\")\n", 1)
    path.write_text(text)
    print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main(sys.argv[1])
