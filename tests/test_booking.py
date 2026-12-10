"""Cal.com meetings: safe redirect links, and a signed, idempotent webhook (rules 2, 3, 19)."""
import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from app import booking, config
from app.db import get_db, init_db
from app.main import app

init_db()
client = TestClient(app, base_url="https://testserver")
SECRET = "s" * 32


@pytest.fixture()
def cal(monkeypatch):
    monkeypatch.setattr(config, "CAL_BOOKING_URL", "https://cal.com/agency/ai-audit")
    monkeypatch.setattr(config, "CAL_WEBHOOK_SECRET", SECRET)


def post(body: dict, secret: str = SECRET):
    raw = json.dumps(body).encode()
    sig = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return client.post("/webhooks/cal", content=raw, headers={"x-cal-signature-256": sig, "content-type": "application/json"})


def event(kind="BOOKING_CREATED", uid="bk_abc123", email="ana@clinic.com", **meta):
    return {"triggerEvent": kind, "payload": {"uid": uid, "title": "AI Search Audit call",
            "startTime": "2026-12-15T15:00:00Z", "endTime": "2026-12-15T15:30:00Z",
            "attendees": [{"name": "Ana Silva", "email": email}], "metadata": meta}}


def test_book_redirect_whitelists_context(cal):
    plan = config.PRICING[0]["name"]
    r = client.get(f"/book?plan={plan}&from=pricing", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("https://cal.com/agency/ai-audit?")
    assert "metadata%5Bplan%5D" in r.headers["location"] and "metadata%5Bsource%5D=pricing" in r.headers["location"]
    r = client.get("/book?plan=<script>&from=evil&r=L1.deadbeef", follow_redirects=False)
    assert r.headers["location"] == "https://cal.com/agency/ai-audit?metadata%5Bsource%5D=landing"


def test_book_falls_back_without_cal(monkeypatch):
    monkeypatch.setattr(config, "CAL_BOOKING_URL", "")
    assert client.get("/book", follow_redirects=False).headers["location"] == "/#contact"


def test_ref_is_signed(cal):
    ref = booking.make_ref(42)
    assert booking.parse_ref(ref) == 42
    assert booking.parse_ref(ref[:-1] + ("0" if ref[-1] != "0" else "1")) is None
    assert booking.parse_ref("L43." + ref.split(".")[1]) is None


def test_webhook_rejects_bad_signature_and_unconfigured(cal, monkeypatch):
    assert post(event(), secret="wrong" * 6).status_code == 401
    monkeypatch.setattr(config, "CAL_WEBHOOK_SECRET", "")
    assert post(event()).status_code == 503


def test_webhook_books_lead_once(cal):
    with get_db() as db:
        lid = db.execute("INSERT INTO leads (token, name, email, source) VALUES ('tok_booking_test_1','Ana','ana@clinic.com','free-check')").lastrowid
    body = event(uid="bk_lead_1", ref=booking.make_ref(lid), plan=config.PRICING[0]["name"], source="free-check")
    assert post(body).text == "booked"
    assert post(body).text == "duplicate"  # Cal.com retries are ignored
    with get_db() as db:
        b = db.execute("SELECT * FROM bookings WHERE uid='bk_lead_1'").fetchone()
        assert b["lead_id"] == lid and b["start_at"].startswith("2026-12-15T15:00") and b["source"] == "free-check"
        assert db.execute("SELECT status FROM leads WHERE id=?", (lid,)).fetchone()["status"] == "call_booked"
        assert db.execute("SELECT COUNT(*) c FROM bookings WHERE uid='bk_lead_1'").fetchone()["c"] == 1


def test_webhook_cancel_and_ping(cal):
    assert post({"triggerEvent": "PING", "payload": {}}).text == "pong"
    post(event(uid="bk_cancel_1", email="x@y.com"))
    assert post(event(kind="BOOKING_CANCELLED", uid="bk_cancel_1", email="x@y.com")).text == "cancelled"
    with get_db() as db:
        assert db.execute("SELECT status FROM bookings WHERE uid='bk_cancel_1'").fetchone()["status"] == "cancelled"


def test_webhook_rejects_junk(cal):
    assert post(event(uid="../../etc")).status_code == 400
    r = client.post("/webhooks/cal", content=b"x" * 70_000, headers={"x-cal-signature-256": "0"})
    assert r.status_code == 413


def test_calls_page_requires_auth():
    assert client.get("/app/bookings").status_code == 401
    r = client.get("/app/bookings", auth=("admin", "correct-horse-battery-staple"))
    assert r.status_code == 200 and "Calls" in r.text
