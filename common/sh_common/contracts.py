"""Event contract validation against events/schemas (used by contract tests and optionally at runtime)."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator

from .config import get_settings


@lru_cache
def _validator(event_type: str, version: int) -> Draft202012Validator | None:
    path = Path(get_settings().topology_file).parent / "schemas" / f"{event_type}.v{version}.json"
    if not path.exists():
        return None
    return Draft202012Validator(json.loads(path.read_text()))


def contract_errors(envelope: dict) -> list[str]:
    v = _validator(envelope.get("event_type", ""), int(envelope.get("event_version", 1)))
    if v is None:
        return [f"no schema for {envelope.get('event_type')} v{envelope.get('event_version')}"]
    return [f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in v.iter_errors(envelope)]
