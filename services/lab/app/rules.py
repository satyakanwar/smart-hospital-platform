"""Reference-range flagging. Pure functions, unit tested in tests/test_rules.py."""
from .models import TestDefinition


def flag_value(test: TestDefinition, value: float) -> tuple[str, bool]:
    if test.critical_low is not None and value <= test.critical_low:
        return "critical_low", True
    if test.critical_high is not None and value >= test.critical_high:
        return "critical_high", True
    if test.ref_low is not None and value < test.ref_low:
        return "low", False
    if test.ref_high is not None and value > test.ref_high:
        return "high", False
    return "normal", False
