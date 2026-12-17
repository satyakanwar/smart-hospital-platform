"""Browser smoke test of every portal page against the running platform (Playwright + Chrome).
Fails if a page shows an error notice or a console error. Screenshots go to reports/ui/."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
URL = os.environ.get("PORTAL_URL", "http://127.0.0.1:5173")
USERS = json.loads((ROOT / ".run" / "demo-users.json").read_text()) if (ROOT / ".run" / "demo-users.json").exists() else {}
OUT = ROOT / "reports" / "ui"
DOCTOR = next((u for u, v in USERS.items() if v["role"] == "doctor"), None)
PAGES = {
    "patient1": ["/patient", "/patient/book", "/patient/appointments", "/patient/records", "/patient/lab", "/patient/bills",
                 "/patient/assistant", "/patient/profile"],
    DOCTOR: ["/doctor", "/doctor/chart", "/doctor/alerts", "/approvals", "/assistant"],
    "nurse1": ["/nurse", "/nurse/vitals", "/beds"],
    "receptionist1": ["/reception", "/reception/register", "/reception/book"],
    "lab1": ["/lab"], "pharmacist1": ["/pharmacy", "/pharmacy/stock", "/approvals"],
    "billing1": ["/billing", "/billing/claims", "/approvals"],
    "admin": ["/admin", "/admin/users", "/admin/doctors", "/beds", "/admin/agents", "/admin/system", "/admin/knowledge"],
}


@pytest.fixture(scope="module")
def browser():
    if not USERS:
        pytest.skip("platform not seeded")
    with sync_playwright() as p:
        chrome = os.environ.get("CHROME") or ("/usr/bin/google-chrome" if Path("/usr/bin/google-chrome").exists() else None)
        # No CHROME set: use Playwright's own browser (python -m playwright install chromium)
        b = p.chromium.launch(executable_path=chrome, headless=True) if chrome else p.chromium.launch(headless=True)
        yield b
        b.close()


@pytest.mark.parametrize("username", [u for u in PAGES if u])
def test_every_page_renders_without_errors(browser, username):
    OUT.mkdir(parents=True, exist_ok=True)
    page = browser.new_page(viewport={"width": 1366, "height": 900})
    errors: list[str] = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "fonts.g" not in m.text else None)
    page.goto(URL + "/login")
    page.get_by_label("Username").fill(username)
    page.get_by_label("Password").fill(USERS[username]["password"])
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_selector("nav.nav")
    for path in PAGES[username]:
        page.goto(URL + path)
        page.wait_for_load_state("networkidle")
        alerts = page.locator(".notice.error").all_inner_texts()
        allergy_banner = [a for a in alerts if a.startswith("Allergies")]
        assert not [a for a in alerts if a not in allergy_banner], f"{username} {path}: {alerts}"
        page.screenshot(path=str(OUT / f"{USERS[username]['role']}{path.replace('/', '_')}.png"), full_page=True)
    assert not errors, errors
    page.close()


def _cancel_upcoming(username: str) -> None:
    """Precondition: no active bookings left over from an interrupted earlier run (they would clash)."""
    import httpx
    api = httpx.Client(base_url=os.environ.get("GATEWAY_URL", "http://localhost:8000") + "/api", timeout=20)
    tok = api.post("/identity/v1/auth/login", json={"username": username,
                                                     "password": USERS[username]["password"]}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    for a in api.get("/appointment/v1/appointments", params={"upcoming": True, "status": "booked", "limit": 100},
                     headers=h).json()["items"]:
        api.post(f"/appointment/v1/appointments/{a['id']}/cancel", json={"reason": "test reset"}, headers=h)


def test_patient_books_through_the_ui(browser):
    _cancel_upcoming("patient8")
    page = browser.new_page(viewport={"width": 1366, "height": 900})
    page.goto(URL + "/login")
    page.get_by_label("Username").fill("patient8")
    page.get_by_label("Password").fill(USERS["patient8"]["password"])
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_selector("nav.nav")
    page.goto(URL + "/patient/book")
    page.get_by_label("Department").select_option("CARD")
    page.wait_for_selector(".slot")
    page.locator(".slot").first.click()
    page.get_by_label("Reason for the visit (optional)").fill("follow-up")
    page.get_by_role("button", name="Book this time").click()
    page.wait_for_selector(".notice.ok")
    page.screenshot(path=str(OUT / "patient_booked.png"), full_page=True)
    page.goto(URL + "/patient/appointments")  # cancel again so the test can be repeated
    page.get_by_role("button", name="Cancel").first.click()
    page.wait_for_selector("text=Appointment cancelled.")
    page.goto(URL + "/patient/assistant")
    page.get_by_label("Your message").fill("What are the ICU visiting hours?")
    page.get_by_role("button", name="Send").click()
    page.wait_for_selector("text=Sources:")
    page.screenshot(path=str(OUT / "patient_assistant.png"), full_page=True)
    page.close()
