"""Create a new service from templates/service so every service starts with the same standards.

Usage: python scripts/new_service.py <dir> <service-name> <db_name>
Example: python scripts/new_service.py patient patient-service patient_db
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "templates" / "service"


def main(directory: str, service_name: str, db_name: str) -> None:
    target = ROOT / "services" / directory
    if target.exists():
        raise SystemExit(f"{target} already exists")
    shutil.copytree(TEMPLATE, target)
    for path in target.rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            text = (text.replace("{{dir}}", directory).replace("{{service_name}}", service_name)
                    .replace("{{db_name}}", db_name))
            path.write_text(text, encoding="utf-8")
    print(f"created {target.relative_to(ROOT)}")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
