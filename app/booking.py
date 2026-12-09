"""Cal.com meetings: booking links that carry context, and a signed webhook that records booked calls.

Flow
1. Every "book a call" button points at our own /book route. It whitelists the plan and source, then
   redirects to your Cal.com event (CAL_BOOKING_URL) with metadata[plan], metadata[source] and, for a
   free-check lead, a signed reference metadata[ref] (never the lead's private result-page token).
2. Cal.com calls POST /webhooks/cal on BOOKING_CREATED / RESCHEDULED / CANCELLED. We verify the
   X-Cal-Signature-256 HMAC (rule 19) before reading anything, ignore duplicates (idempotent), store the
   booking, and move the matching lead or prospect to "call booked".
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from datetime import datetime
from urllib.parse import urlencode

from . import config, security
from .db import get_db

EVENTS = {"BOOKING_CREATED": "booked", "BOOKING_RESCHEDULED": "booked", "BOOKING_CANCELLED": "cancelled"}
SOURCES = {"pricing", "contact", "free-check", "landing", "report", "leadgen"}
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,24}$")
UID_RE = re.compile(r"^[A-Za-z0-9_-]{6,100}$")
REF_RE = re.compile(r"^L(\d{1,10})\.([0-9a-f]{20})$")
BOOKING_URL_RE = re.compile(r"^https://[a-z0-9.-]+\.[a-z]{2,}/[A-Za-z0-9_\-/]{1,200}$")


def enabled() -> bool:
    return bool(config.CAL_BOOKING_URL)


# --------------------------------------------------------------------------- outbound links
def make_ref(lead_id: int) -> str:
    """Unforgeable lead reference to put in the booking metadata (HMAC with the webhook secret)."""
    mac = hmac.new(_ref_key(), f"lead:{lead_id}".encode(), hashlib.sha256).hexdigest()[:20]
    return f"L{lead_id}.{mac}"


def parse_ref(ref: str) -> int | None:
    m = REF_RE.match(ref or "")
    if not m:
        return None
    lead_id = int(m.group(1))
    return lead_id if hmac.compare_digest(make_ref(lead_id), ref) else None


def _ref_key() -> bytes:
    # A separate derived key, so a leaked ref never helps forge a webhook signature.
    return hashlib.sha256(b"booking-ref|" + (config.CAL_WEBHOOK_SECRET or config.ADMIN_PASSWORD or "dev").encode()).digest()


def booking_link(plan: str = "", source: str = "", ref: str = "", name: str = "", email: str = "") -> str:
    """The Cal.com URL with whitelisted metadata. Only server-validated values are added."""
    params: dict[str, str] = {}
    if name:
        params["name"] = name[:100]
    if email and EMAIL_RE.match(email):
        params["email"] = email
    if plan in {p["name"] for p in config.PRICING}:
        params["metadata[plan]"] = plan
    if source in SOURCES:
        params["metadata[source]"] = source
    if parse_ref(ref):
        params["metadata[ref]"] = ref
    return config.CAL_BOOKING_URL + ("?" + urlencode(params) if params else "")


def prefill_for_ref(ref: str) -> tuple[str, str]:
    """Name and email of the lead behind a valid ref, so the Cal.com form is already filled in."""
    lead_id = parse_ref(ref)
    if not lead_id:
        return "", ""
    with get_db() as db:
        row = db.execute("SELECT name, email FROM leads WHERE id=?", (lead_id,)).fetchone()
    return (row["name"] or "", row["email"] or "") if row else ("", "")


# --------------------------------------------------------------------------- inbound webhook
def _when(value) -> str:
    """Normalise an ISO timestamp; reject anything else."""
    if not isinstance(value, str) or len(value) > 40:
        return ""
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).isoformat(timespec="minutes")
    except ValueError:
        return ""


def handle_webhook(raw: bytes, signature: str) -> tuple[int, str]:
    """Verify, de-duplicate and apply one Cal.com webhook. Returns (HTTP status, short reason)."""
    if not config.CAL_WEBHOOK_SECRET:
        return 503, "webhook not configured"
    if not security.verify_webhook_signature(config.CAL_WEBHOOK_SECRET, raw, signature):
        return 401, "bad signature"
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return 400, "invalid json"
    if not isinstance(data, dict):
        return 400, "invalid payload"
    event = data.get("triggerEvent")
    if event == "PING":
        return 200, "pong"
    if event not in EVENTS:
        return 200, "ignored"
    p = data.get("payload") if isinstance(data.get("payload"), dict) else {}
    uid = str(p.get("uid") or "")
    if not UID_RE.match(uid):
        return 400, "missing booking uid"

    # Idempotency: the same event for the same booking is applied once, however often Cal.com retries.
    event_key = hashlib.sha256(f"{event}|{uid}|{p.get('startTime')}".encode()).hexdigest()
    attendees = p.get("attendees") if isinstance(p.get("attendees"), list) else []
    first = attendees[0] if attendees and isinstance(attendees[0], dict) else {}
    email = str(first.get("email") or "").strip().lower()
    email = email if EMAIL_RE.match(email) else ""
    name = str(first.get("name") or "")[:200]
    meta = p.get("metadata") if isinstance(p.get("metadata"), dict) else {}
    plan = str(meta.get("plan") or "")
    plan = plan if plan in {x["name"] for x in config.PRICING} else ""
    source = str(meta.get("source") or "")
    source = source if source in SOURCES else ""
    lead_id = parse_ref(str(meta.get("ref") or ""))
    status = EVENTS[event]
    start, end = _when(p.get("startTime")), _when(p.get("endTime"))
    title = str(p.get("title") or "")[:200]
    old_uid = str(p.get("rescheduleUid") or p.get("fromReschedule") or "")

    with get_db() as db:
        if db.execute("INSERT OR IGNORE INTO booking_events (event_key, event, uid) VALUES (?,?,?)",
                      (event_key, event, uid)).rowcount == 0:
            return 200, "duplicate"
        if not lead_id and email:
            row = db.execute("SELECT id FROM leads WHERE lower(email)=? ORDER BY id DESC LIMIT 1", (email,)).fetchone()
            lead_id = row["id"] if row else None
        prospect = db.execute("SELECT id FROM prospects WHERE lower(email)=? ORDER BY id DESC LIMIT 1",
                              (email,)).fetchone() if email else None
        db.execute(
            """INSERT INTO bookings (uid, status, title, start_at, end_at, name, email, plan, source, lead_id, prospect_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(uid) DO UPDATE SET status=excluded.status, title=excluded.title, start_at=excluded.start_at,
                 end_at=excluded.end_at, updated_at=CURRENT_TIMESTAMP""",
            (uid, status, title, start, end, name, email, plan, source, lead_id, prospect["id"] if prospect else None))
        if event == "BOOKING_RESCHEDULED" and UID_RE.match(old_uid):
            db.execute("UPDATE bookings SET status='rescheduled', updated_at=CURRENT_TIMESTAMP WHERE uid=?", (old_uid,))
        if status == "booked":
            if lead_id:
                db.execute("UPDATE leads SET status='call_booked' WHERE id=? AND status IN ('new','contacted')", (lead_id,))
            if prospect:
                db.execute("""UPDATE prospects SET status='call_booked' WHERE id=?
                              AND status NOT IN ('call_booked','proposal','client')""", (prospect["id"],))
    return 200, status


def upcoming(db, limit: int = 200) -> list[dict]:
    return [dict(r) for r in db.execute(
        """SELECT b.*, l.website AS lead_website, p.company AS prospect_company FROM bookings b
           LEFT JOIN leads l ON l.id=b.lead_id LEFT JOIN prospects p ON p.id=b.prospect_id
           ORDER BY (b.status='booked') DESC, b.start_at LIMIT ?""", (limit,))]
