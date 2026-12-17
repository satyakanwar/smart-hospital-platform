"""Small deterministic language helpers used when no model is configured (and to verify model output)."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Kolkata")
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
DEPARTMENT_WORDS = {
    "DERM": ["skin", "rash", "derma", "itch", "acne", "eczema", "mole", "hair loss"],
    "CARD": ["heart", "cardio", "palpitation", "blood pressure", "bp"],
    "ORTH": ["bone", "joint", "knee", "back pain", "ortho", "fracture", "shoulder", "sprain"],
    "PAED": ["child", "children", "kid", "baby", "paediatric", "pediatric", "son", "daughter"],
    "ENT": ["ear", "nose", "throat", "ent", "sinus", "tonsil", "hearing"],
    "OBGY": ["pregnan", "gynae", "gyne", "obstetric", "period", "menstrua"],
    "GMED": ["general", "fever", "cold", "cough", "physician", "checkup", "check-up", "diabetes", "tired"],
}


def today() -> date:
    return datetime.now(TZ).date()


def parse_department(text: str) -> str | None:
    t = text.lower()
    for code in DEPARTMENT_WORDS:
        if re.search(rf"\b{code.lower()}\b", t):
            return code
    for code, words in DEPARTMENT_WORDS.items():
        if any(re.search(rf"\b{re.escape(w)}", t) for w in words):
            return code
    return None


def parse_date(text: str) -> date | None:
    t = text.lower()
    if m := re.search(r"\b(\d{4}-\d{2}-\d{2})\b", t):
        return date.fromisoformat(m.group(1))
    if "day after tomorrow" in t:
        return today() + timedelta(days=2)
    if "tomorrow" in t:
        return today() + timedelta(days=1)
    if "today" in t:
        return today()
    for i, wd in enumerate(WEEKDAYS):
        if re.search(rf"\b{wd}\b", t):
            delta = (i - today().weekday()) % 7 or 7
            return today() + timedelta(days=delta)
    if "next week" in t:
        return today() + timedelta(days=7 - today().weekday())
    return None


def parse_part_of_day(text: str) -> str | None:
    t = text.lower()
    for p in ("morning", "afternoon", "evening"):
        if p in t:
            return p
    return None


def parse_choice(text: str, n: int) -> int | None:
    """Explicit selection of option 1..n. Returns a 0-based index or None. Never guesses."""
    t = text.lower().strip()
    words = {"first": 0, "1st": 0, "one": 0, "second": 1, "2nd": 1, "two": 1, "third": 2, "3rd": 2, "three": 2}
    if m := re.search(r"\b([1-9])\b", t):
        i = int(m.group(1)) - 1
        return i if i < n else None
    for w, i in words.items():
        if re.search(rf"\b{w}\b", t) and i < n:
            return i
    if n == 1 and re.search(r"\b(yes|yeah|yep|confirm|book it|go ahead|ok|okay|sure)\b", t):
        return 0
    return None


def is_decline(text: str) -> bool:
    return bool(re.search(r"\b(no|nope|cancel that|don'?t|stop|never ?mind|not now)\b", text.lower()))


def local_time(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone(TZ).strftime("%a %d %b, %I:%M %p")
