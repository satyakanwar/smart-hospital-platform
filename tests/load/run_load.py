"""Load test for the patient-facing booking journey (case study 7.9 and NFR performance targets).

Each virtual patient signs in once, then loops: list departments -> search slots -> view own appointments ->
(every 4th loop) book a slot and cancel it again, so the test leaves no bookings behind. Uses only httpx;
no external load tool is needed. Thresholds are enforced and written to a JSON report.

    python tests/load/run_load.py --base-url http://localhost:8000 --users 20 --duration 60
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import time
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
THRESHOLDS = {"error_rate": 0.01, "p95_ms": {"book": 800, "search_slots": 500, "my_appointments": 500,
                                              "departments": 500, "cancel": 800}}


class Stats:
    def __init__(self) -> None:
        self.lat: dict[str, list[float]] = defaultdict(list)
        self.err: dict[str, int] = defaultdict(int)
        self.conflicts = 0

    def record(self, name: str, ms: float, ok: bool) -> None:
        self.lat[name].append(ms)
        if not ok:
            self.err[name] += 1


async def timed(stats: Stats, name: str, coro, ok_codes=(200, 201)) -> httpx.Response | None:
    t = time.perf_counter()
    try:
        r = await coro
    except httpx.HTTPError:
        stats.record(name, (time.perf_counter() - t) * 1000, False)
        return None
    ok = r.status_code in ok_codes
    if r.status_code == 409 and name == "book":
        stats.conflicts += 1  # another user won the slot: correct behaviour, not an error
        ok = True
    stats.record(name, (time.perf_counter() - t) * 1000, ok)
    return r


async def patient(i: int, base: str, creds: tuple[str, str], stop_at: float, stats: Stats) -> None:
    async with httpx.AsyncClient(base_url=f"{base}/api", timeout=30) as c:
        r = await c.post("/identity/v1/auth/login", json={"username": creds[0], "password": creds[1]})
        r.raise_for_status()
        c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        loop = 0
        while time.time() < stop_at:
            loop += 1
            deps = await timed(stats, "departments", c.get("/staff/v1/departments"))
            codes = [d["code"] for d in deps.json()] if deps is not None and deps.status_code == 200 else ["GMED"]
            day = (date.today() + timedelta(days=random.randint(1, 5))).isoformat()
            slots = await timed(stats, "search_slots", c.get("/staff/v1/slots", params={
                "department": random.choice(codes), "date": day}))
            await timed(stats, "my_appointments", c.get("/appointment/v1/appointments"))
            if loop % 4 == 0 and slots is not None and slots.status_code == 200 and slots.json():
                slot = random.choice(slots.json()[:10])
                booked = await timed(stats, "book", c.post("/appointment/v1/appointments",
                                                           json={"slot_id": slot["id"], "reason": "load test"}),
                                     ok_codes=(201,))
                if booked is not None and booked.status_code == 201:
                    await timed(stats, "cancel", c.post(f"/appointment/v1/appointments/{booked.json()['id']}/cancel",
                                                        json={"reason": "load test cleanup"}))
            await asyncio.sleep(random.uniform(0.2, 1.0))  # think time


def pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))]


async def main_async(a) -> int:
    users = json.loads((ROOT / ".run" / "demo-users.json").read_text())
    patients = [(u, v["password"]) for u, v in users.items() if v["role"] == "patient"]
    stats, stop_at = Stats(), time.time() + a.duration
    started = time.time()
    await asyncio.gather(*(patient(i, a.base_url, patients[i % len(patients)], stop_at, stats)
                           for i in range(a.users)))
    elapsed = time.time() - started
    total = sum(map(len, stats.lat.values()))
    errors = sum(stats.err.values())
    report = {"users": a.users, "duration_s": round(elapsed, 1), "requests": total,
              "throughput_rps": round(total / elapsed, 1), "error_rate": round(errors / max(total, 1), 4),
              "booking_conflicts_409": stats.conflicts, "endpoints": {}}
    for name, v in sorted(stats.lat.items()):
        report["endpoints"][name] = {"count": len(v), "errors": stats.err[name], "p50_ms": round(pct(v, 50), 1),
                                     "p95_ms": round(pct(v, 95), 1), "p99_ms": round(pct(v, 99), 1),
                                     "mean_ms": round(statistics.fmean(v), 1)}
    checks = {"error_rate": report["error_rate"] <= THRESHOLDS["error_rate"]}
    for name, limit in THRESHOLDS["p95_ms"].items():
        if name in report["endpoints"]:
            checks[f"p95_{name}"] = report["endpoints"][name]["p95_ms"] <= limit
    report["checks"], report["passed"] = checks, all(checks.values())
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(report, indent=2))
    print(f"{a.users} users, {report['duration_s']} s, {total} requests, {report['throughput_rps']} req/s, "
          f"error rate {report['error_rate']:.2%}, 409 conflicts {stats.conflicts}")
    print(f"{'endpoint':<16}{'count':>7}{'err':>5}{'p50':>8}{'p95':>8}{'p99':>8}  (ms)")
    for name, e in report["endpoints"].items():
        print(f"{name:<16}{e['count']:>7}{e['errors']:>5}{e['p50_ms']:>8}{e['p95_ms']:>8}{e['p99_ms']:>8}")
    for k, ok in checks.items():
        print(f"{'PASS' if ok else 'FAIL'}  {k}")
    return 0 if report["passed"] else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://localhost:8000")
    ap.add_argument("--users", type=int, default=20)
    ap.add_argument("--duration", type=int, default=60)
    ap.add_argument("--out", default=str(ROOT / "reports" / "load.json"))
    return asyncio.run(main_async(ap.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
