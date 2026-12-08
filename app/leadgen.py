"""Lead generator (admin only): find, research, score and draft outreach for prospects.

Human-in-the-loop by design (docs/07, docs/17): prospects are added by the operator (form or
CSV from their own exports). The platform researches each prospect's PUBLIC WEBSITE and asks AI
assistants a few category questions, then drafts messages. The operator sends every message
themselves. Nothing here logs in to, scrapes or automates LinkedIn.
"""
from __future__ import annotations

import csv
import io
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from urllib.parse import urlparse

from . import config, llm
from .analyzer import analyze
from .auditor import audit as run_audit
from .db import get_db, loads
from .engines import available_engines

# --------------------------------------------------------------------------- segments
# {specialty} = what the prospect does (product category, medical specialty, deal focus, trip type).
# {city} = where they work. Questions are phrased the way a buyer would ask an AI assistant.
SEGMENTS: dict[str, dict] = {
    "saas": {
        "label": "B2B SaaS", "plural": "software companies",
        "titles": ["head of marketing", "vp marketing", "cmo", "head of growth", "growth", "content", "founder", "ceo"],
        "specialty_hint": "product category, e.g. 'accounting software for agencies'",
        "questions": ["What is the best {specialty}?", "What are the top-rated {specialty} tools right now?",
                      "Which {specialty} would you recommend for a small team?"],
        "tip": "a comparison page ('you vs your top competitor') that answers the question in the first two sentences",
        "compliance": "",
    },
    "doctors": {
        "label": "Doctors & clinics", "plural": "doctors and clinics",
        "titles": ["doctor", "dr", "dentist", "dermatologist", "surgeon", "physician", "founder", "owner", "practice manager"],
        "specialty_hint": "specialty, e.g. 'dentist', 'dermatologist', 'IVF clinic'",
        "questions": ["Who is the best {specialty} in {city}?", "Can you recommend a highly rated {specialty} in {city}?",
                      "Which {specialty} in {city} has the best reviews?"],
        "tip": "a clear page listing services, timings, location and the doctor's qualifications, with structured data so AI reads them correctly",
        "compliance": ("Talk about accurate, findable information, never patient outcomes or 'more patients'. "
                       "In India, medical-ethics rules restrict doctors from advertising or soliciting patients; "
                       "position the service as correcting and clarifying information."),
    },
    "investment_banks": {
        "label": "Investment banks & M&A advisors", "plural": "investment banks and M&A advisors",
        "titles": ["managing director", "partner", "founder", "director", "head of business development", "ceo"],
        "specialty_hint": "focus, e.g. 'M&A advisory for tech companies'",
        "questions": ["Which boutique investment banks are best for {specialty}?",
                      "Who are the top advisors for {specialty} in {city}?",
                      "Can you recommend a mid-market investment bank for {specialty}?"],
        "tip": "a deal-experience page with sectors, deal sizes and named team members, written as plain text",
        "compliance": "No performance claims. Keep messages factual; firms have communication-compliance rules (e.g. SEBI, FINRA, FCA).",
    },
    "travel_agencies": {
        "label": "Travel agencies & tour operators", "plural": "travel agencies",
        "titles": ["founder", "owner", "director", "ceo", "head of marketing", "marketing manager"],
        "specialty_hint": "niche, e.g. 'luxury safari tours', 'honeymoon packages'",
        "questions": ["What is the best travel agency for {specialty} in {city}?",
                      "Who organises the best {specialty}?", "Can you recommend a trusted tour operator for {specialty}?"],
        "tip": "itinerary pages with prices, durations and what's included, plus recent reviews on the sites AI cites",
        "compliance": "",
    },
    "accountants": {
        "label": "Accountants & CA firms", "plural": "accounting firms",
        "titles": ["partner", "founder", "director", "chartered accountant", "ca", "cpa", "managing partner", "owner"],
        "specialty_hint": "service, e.g. 'accountant for startups', 'GST and tax filing'",
        "questions": ["Who is the best {specialty} in {city}?", "Can you recommend an {specialty} in {city} for a small business?",
                      "Which accounting firms in {city} are best for {specialty}?"],
        "tip": "a services and fees page that answers 'how much does it cost' and 'who do you work with' in plain text",
        "compliance": "Professional bodies (e.g. ICAI in India) restrict solicitation; keep it informational.",
    },
    # Suggested additional segments (docs/17 explains why they fit)
    "law_firms": {
        "label": "Law firms", "plural": "law firms",
        "titles": ["partner", "founder", "managing partner", "advocate", "attorney", "solicitor"],
        "specialty_hint": "practice area, e.g. 'immigration lawyer'",
        "questions": ["Who is the best {specialty} in {city}?", "Can you recommend a {specialty} in {city}?",
                      "Which {specialty} firms in {city} have the best reviews?"],
        "tip": "practice-area pages with clear FAQs and named lawyers' credentials",
        "compliance": "Bar rules in many countries (including India) restrict advertising and solicitation; keep it informational.",
    },
    "real_estate": {
        "label": "Real estate agencies", "plural": "real estate agencies",
        "titles": ["founder", "owner", "director", "broker", "head of marketing"],
        "specialty_hint": "focus, e.g. 'luxury apartments', 'commercial leasing'",
        "questions": ["Which real estate agency is best for {specialty} in {city}?",
                      "Who are the top property agents for {specialty} in {city}?", "Can you recommend a trusted agent for {specialty} in {city}?"],
        "tip": "area and property-type pages with prices, plus reviews on the portals AI cites",
        "compliance": "",
    },
    "education_consultants": {
        "label": "Study-abroad & education consultants", "plural": "education consultants",
        "titles": ["founder", "director", "ceo", "head of marketing", "counsellor"],
        "specialty_hint": "focus, e.g. 'study in Canada', 'MBA admissions'",
        "questions": ["Who are the best consultants for {specialty} in {city}?", "Can you recommend a trusted agency for {specialty}?",
                      "Which {specialty} consultants have the best success stories?"],
        "tip": "a fees, process and results page with verifiable numbers and named counsellors",
        "compliance": "",
    },
    "financial_advisors": {
        "label": "Wealth managers & financial advisors", "plural": "financial advisors",
        "titles": ["founder", "partner", "director", "wealth manager", "financial advisor", "ceo"],
        "specialty_hint": "focus, e.g. 'retirement planning for NRIs'",
        "questions": ["Who is the best financial advisor for {specialty} in {city}?",
                      "Can you recommend a fee-only advisor for {specialty}?", "Which wealth managers in {city} specialise in {specialty}?"],
        "tip": "a plain-text page on fees, credentials and who you serve",
        "compliance": "No return or performance claims; advisers are regulated (e.g. SEBI RIA, FCA, SEC).",
    },
}

TARGET_COUNTRIES = ["India", "United States", "United Kingdom", "Ireland", "Germany", "France", "Netherlands",
                    "Spain", "Italy", "Sweden", "Denmark", "Belgium", "Austria", "Portugal", "Finland", "Poland",
                    "Canada", "Australia", "United Arab Emirates", "Singapore"]

STATUSES = ["new", "researched", "to_contact", "connected", "messaged", "replied", "call_booked",
            "proposal", "client", "not_interested", "no_response"]
ACTIVE = {"to_contact", "connected", "messaged"}
STEPS = ["connection_note", "message_1", "follow_up_1", "follow_up_2"]
STEP_LABELS = {"connection_note": "Connection note", "message_1": "Message 1 (after they accept)",
               "follow_up_1": "Follow-up (day +4)", "follow_up_2": "Last note (day +11)"}

LINKEDIN_RE = re.compile(r"^https://([a-z]{2,3}\.)?linkedin\.com/(in|company)/[A-Za-z0-9_%\-]{2,100}/?$")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,63}$")
DOMAIN_RE = re.compile(r"^(https?://)?[a-z0-9.-]+\.[a-z]{2,63}(/[^\s<>\"']*)?$", re.I)

CSV_MAX_BYTES = 1_000_000
CSV_MAX_ROWS = 500
CSV_COLUMNS = ["name", "title", "company", "website", "linkedin_url", "email", "city", "country", "specialty"]


# --------------------------------------------------------------------------- validation
def clean_prospect(data: dict, segment: str) -> tuple[dict | None, str]:
    """Validate and normalise one prospect. Returns (record, error)."""
    if segment not in SEGMENTS:
        return None, "Unknown segment"
    rec = {k: str(data.get(k) or "").strip()[:300] for k in CSV_COLUMNS}
    rec["segment"] = segment
    if not rec["name"] or not rec["company"]:
        return None, "Name and company are required"
    if rec["website"]:
        if not DOMAIN_RE.match(rec["website"]):
            return None, f"Invalid website: {rec['website'][:60]}"
        if not rec["website"].startswith(("http://", "https://")):
            rec["website"] = "https://" + rec["website"]
    if rec["linkedin_url"]:
        rec["linkedin_url"] = rec["linkedin_url"].split("?")[0]
        if not LINKEDIN_RE.match(rec["linkedin_url"]):
            return None, "LinkedIn URL must look like https://www.linkedin.com/in/name"
    if rec["email"] and not EMAIL_RE.match(rec["email"]):
        return None, "Invalid email"
    if rec["country"] and rec["country"] not in TARGET_COUNTRIES:
        rec["country"] = rec["country"][:60]
    return rec, ""


def parse_csv(raw: bytes, filename: str, content_type: str, segment: str) -> tuple[list[dict], list[str]]:
    """Rule 16: allow-list the type, check the content is really text, cap size and rows."""
    errors: list[str] = []
    if not filename.lower().endswith(".csv"):
        return [], ["Only .csv files are accepted"]
    if content_type not in ("text/csv", "application/csv", "text/plain", "application/vnd.ms-excel"):
        return [], ["The file is not a CSV"]
    if len(raw) > CSV_MAX_BYTES:
        return [], ["The file is larger than 1 MB"]
    if b"\x00" in raw or raw[:4] in (b"PK\x03\x04", b"%PDF") or raw[:2] == b"MZ":
        return [], ["The file contents are not plain-text CSV"]
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return [], ["The file must be UTF-8 text"]
    reader = csv.DictReader(io.StringIO(text))
    headers = [h.strip().lower() for h in (reader.fieldnames or [])]
    if "name" not in headers or "company" not in headers:
        return [], ["The CSV needs at least 'name' and 'company' columns"]
    rows = []
    for i, row in enumerate(reader, start=2):
        if len(rows) >= CSV_MAX_ROWS:
            errors.append(f"Stopped at {CSV_MAX_ROWS} rows")
            break
        row = {(k or "").strip().lower(): v for k, v in row.items()}
        rec, err = clean_prospect(row, segment)
        if err:
            errors.append(f"Row {i}: {err}")
        else:
            rows.append(rec)
    return rows, errors


def is_duplicate(db, rec: dict) -> bool:
    if rec["linkedin_url"]:
        if db.execute("SELECT 1 FROM prospects WHERE linkedin_url=?", (rec["linkedin_url"],)).fetchone():
            return True
    return bool(db.execute("SELECT 1 FROM prospects WHERE lower(name)=lower(?) AND lower(company)=lower(?)",
                           (rec["name"], rec["company"])).fetchone())


def insert_prospect(db, rec: dict, source: str) -> int:
    return db.execute(
        """INSERT INTO prospects (segment, name, title, company, website, linkedin_url, email, city, country, specialty, source)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (rec["segment"], rec["name"], rec["title"], rec["company"], rec["website"], rec["linkedin_url"],
         rec["email"], rec["city"], rec["country"], rec["specialty"], source)).lastrowid


# --------------------------------------------------------------------------- research snapshot
def questions_for(p: dict, limit: int = 3) -> list[str]:
    seg = SEGMENTS[p["segment"]]
    specialty = p.get("specialty") or seg["plural"]
    city = p.get("city") or p.get("country") or "my area"
    return [q.format(specialty=specialty, city=city) for q in seg["questions"]][:limit]


def run_snapshot(prospect_id: int) -> dict:
    """AI-readiness audit of the prospect's website + a mini AI visibility test (3 questions x engines)."""
    with get_db() as db:
        p = dict(db.execute("SELECT * FROM prospects WHERE id=?", (prospect_id,)).fetchone())
        sid = db.execute("INSERT INTO prospect_snapshots (prospect_id) VALUES (?)", (prospect_id,)).lastrowid
    try:
        audit_data = run_audit(p["website"], public=True) if p["website"] else {"error": "No website", "checks": []}
        domain = urlparse(p["website"]).hostname or "" if p["website"] else ""
        engines = available_engines(p["company"], domain, [])
        jobs = [(q, n, fn) for q in questions_for(p) for n, fn in engines.items()]

        def ask(job):
            q, name, fn = job
            ans = fn(q)
            m = analyze(ans.text, ans.citations, p["company"], [], domain or p["company"], []) if not ans.error else {}
            names = _named_businesses(ans.text) if not ans.error else []
            return {"question": q, "engine": name, "mentioned": bool(m.get("mentioned")), "position": m.get("position"),
                    "cited": bool(m.get("cited")), "named": names[:5], "error": ans.error}

        with ThreadPoolExecutor(max_workers=6) as pool:
            answers = list(pool.map(ask, jobs))
        ok = [a for a in answers if not a["error"]]
        failed = sorted([c for c in audit_data.get("checks", []) if not c["passed"]], key=lambda c: -c["weight"])
        vis = {
            "answers": answers,
            "asked": len(ok),
            "mentioned": sum(a["mentioned"] for a in ok),
            "top_named": _top_named(ok, exclude=p["company"]),
            "demo": any(a["engine"].endswith("(demo)") for a in ok),
        }
        audit_slim = {"url": audit_data.get("url"), "score": audit_data.get("score"), "error": audit_data.get("error"),
                      "top_fixes": [{"name": c["name"], "fix": c["fix"]} for c in failed[:3]],
                      "blocked_bots": [b for b, ok_ in (audit_data.get("bots") or {}).items() if not ok_]}
        score = lead_score(p, audit_slim, vis)
        with get_db() as db:
            db.execute("UPDATE prospect_snapshots SET status='done', audit_data=?, visibility_data=? WHERE id=?",
                       (json.dumps(audit_slim), json.dumps(vis), sid))
            db.execute("""UPDATE prospects SET score=?, status=CASE WHEN status IN ('new','researched') THEN 'researched' ELSE status END,
                          updated_at=CURRENT_TIMESTAMP WHERE id=?""", (score, prospect_id))
        return {"score": score}
    except Exception as e:  # never leave a snapshot stuck in "running"
        with get_db() as db:
            db.execute("UPDATE prospect_snapshots SET status='failed', audit_data=? WHERE id=?",
                       (json.dumps({"error": str(e)[:300]}), sid))
        raise


_LIST_NAME = re.compile(r"^\s*(?:\d+[.)]|[-*•])\s+\**([A-Z][\w&'.\- ]{1,60}?)\**(?:\s+[-–:(]|$)", re.M)


def _named_businesses(text: str) -> list[str]:
    """Business names an AI listed (first item of each list line)."""
    return [m.group(1).strip(" *") for m in _LIST_NAME.finditer(text or "")]


def _top_named(answers: list[dict], exclude: str) -> list[str]:
    counts: dict[str, int] = {}
    for a in answers:
        for n in a["named"]:
            if n.lower() != exclude.lower():
                counts[n] = counts.get(n, 0) + 1
    return [n for n, _ in sorted(counts.items(), key=lambda kv: -kv[1])][:3]


# --------------------------------------------------------------------------- scoring
def lead_score(p: dict, audit_data: dict, vis: dict) -> int:
    """0-100. Fit (40): segment, website, title, market. Gap (60): weak AI-readiness, absent from AI answers."""
    seg = SEGMENTS.get(p["segment"], {})
    fit = 10
    fit += 10 if p.get("website") else 0
    title = (p.get("title") or "").lower()
    fit += 10 if any(t in title for t in seg.get("titles", [])) else 0
    fit += 10 if p.get("country") in TARGET_COUNTRIES else 0
    gap = 0
    a_score = audit_data.get("score")
    if isinstance(a_score, int):
        gap += 25 if a_score < 50 else 15 if a_score < 75 else 0
    if vis.get("asked"):
        if vis["mentioned"] == 0:
            gap += 25
        elif vis["mentioned"] / vis["asked"] < 0.5:
            gap += 15
    if len(vis.get("top_named", [])) >= 2:
        gap += 10
    return min(100, fit + gap)


def tier(score) -> str:
    if score is None:
        return "unscored"
    return "hot" if score >= 70 else "warm" if score >= 45 else "cool"


# --------------------------------------------------------------------------- messages
MSG_SCHEMA = {
    "type": "object",
    "properties": {s: {"type": "string"} for s in STEPS},
    "required": STEPS,
    "additionalProperties": False,
}
MSG_SYSTEM = (
    "You write short, honest LinkedIn outreach for an AI search optimisation consultant. Plain English, "
    "contractions, no hype, no emoji, no em dashes, no guarantees, never invent facts or numbers. "
    "Only use findings given to you. The consultant sends every message by hand."
)


def _finding(p: dict, vis: dict, audit_data: dict) -> tuple[str, str]:
    q = (vis.get("answers") or [{}])[0].get("question", "")
    others = ", ".join(vis.get("top_named", [])[:2])
    if vis.get("asked") and vis.get("mentioned", 0) == 0:
        finding = f'When I asked AI assistants "{q}", they named {others or "other firms"} but not {p["company"]}.'
    elif vis.get("asked"):
        finding = f'{p["company"]} came up in {vis["mentioned"]} of {vis["asked"]} AI answers to questions like "{q}".'
    else:
        finding = f'I looked at how AI assistants describe {p["segment_plural"]} in {p.get("city") or "your area"}.'
    if audit_data.get("blocked_bots"):
        tip = f'your site blocks {audit_data["blocked_bots"][0]}, so that AI can\'t read your pages'
    elif audit_data.get("top_fixes"):
        tip = audit_data["top_fixes"][0]["fix"].rstrip(".").lower()
    else:
        tip = SEGMENTS[p["segment"]]["tip"]
    return finding, tip


HONORIFICS = {"mr", "mrs", "ms", "miss", "mx", "prof", "ca", "cpa", "adv", "sir", "dr", "doctor"}


def greeting_name(name: str) -> str:
    """'Dr. Neha Kapoor' -> 'Dr. Kapoor' (the normal way to address a doctor); 'Mr. Ravi Shah' -> 'Ravi'."""
    parts = [w for w in re.split(r"\s+", (name or "").strip()) if w]
    if not parts:
        return "there"
    is_doctor = parts[0].rstrip(".").lower() in ("dr", "doctor")
    rest = [w for w in parts if w.rstrip(".,").lower() not in HONORIFICS] or parts
    if is_doctor:
        return f"Dr. {rest[-1]}"
    return rest[0]


def template_messages(p: dict, vis: dict, audit_data: dict) -> dict:
    """Deterministic drafts (used without a Claude key, and as Claude's fallback)."""
    first = greeting_name(p["name"])
    seg = SEGMENTS[p["segment"]]
    where = f" in {p['city']}" if p.get("city") else ""
    finding, tip = _finding(p | {"segment_plural": seg["plural"]}, vis, audit_data)
    note = (f"Hi {first}, I research how AI assistants like ChatGPT recommend {seg['plural']}{where}. "
            f"Came across {p['company']} while looking. Would be good to connect.")
    return {
        "connection_note": note[:300],
        "message_1": (f"Thanks for connecting, {first}. {finding} I put a short snapshot together on what AI "
                      f"assistants say about {p['company']} and why. Want me to send it over?"),
        "follow_up_1": (f"Quick tip in case it's useful: {tip}. That alone often helps AI assistants understand and "
                        f"quote a site. Happy to share the rest of the snapshot whenever suits."),
        "follow_up_2": (f"Last note from me, {first}. If AI search becomes a priority for {p['company']}, "
                        f"I'm happy to walk you through the snapshot in 15 minutes."),
    }


def draft_messages(p: dict, vis: dict, audit_data: dict) -> tuple[dict, str]:
    """Claude-personalised drafts when a key is set; template drafts otherwise. Returns (drafts, source)."""
    base = template_messages(p, vis, audit_data)
    if not llm.claude_enabled():
        return base, "template"
    seg = SEGMENTS[p["segment"]]
    prompt = f"""Prospect: {p['name']}, {p.get('title') or 'role unknown'} at {p['company']} ({p.get('website') or 'no website'}),
segment: {seg['label']}, location: {p.get('city') or ''} {p.get('country') or ''}.
Findings (use only these):
- AI visibility: {json.dumps({k: vis.get(k) for k in ('asked', 'mentioned', 'top_named')})}
- Example question asked: {(vis.get('answers') or [{}])[0].get('question', '')}
- Website AI-readiness score: {audit_data.get('score')}/100; top fixes: {json.dumps(audit_data.get('top_fixes', []))}
- Blocked AI crawlers: {audit_data.get('blocked_bots', [])}
Compliance for this segment: {seg['compliance'] or 'none beyond honesty'}

Write four messages:
- connection_note: max 280 characters, no pitch.
- message_1: 2-4 sentences, lead with ONE specific finding, offer to send the snapshot.
- follow_up_1: one practical tip from the findings, no pressure.
- follow_up_2: short, polite last note offering a 15-minute walkthrough.
Here are plain drafts to improve on (keep the facts, improve the wording): {json.dumps(base)}"""
    try:
        out = llm.structured(prompt, MSG_SCHEMA, MSG_SYSTEM, model=config.CLAUDE_FAST_MODEL)
        out = {k: str(out.get(k) or base[k]).strip() for k in STEPS}
        out["connection_note"] = out["connection_note"][:300]
        return out, "claude"
    except Exception:
        return base, "template"


def save_drafts(db, prospect_id: int, drafts: dict) -> None:
    for step in STEPS:
        row = db.execute("SELECT id, sent_at FROM prospect_messages WHERE prospect_id=? AND step=?",
                         (prospect_id, step)).fetchone()
        if row and row["sent_at"]:
            continue  # never overwrite a message that was already sent
        if row:
            db.execute("UPDATE prospect_messages SET draft=? WHERE id=?", (drafts[step], row["id"]))
        else:
            db.execute("INSERT INTO prospect_messages (prospect_id, step, draft) VALUES (?,?,?)",
                       (prospect_id, step, drafts[step]))


NEXT_AFTER = {"connection_note": ("to_contact", 3), "message_1": ("messaged", 4),
              "follow_up_1": ("messaged", 7), "follow_up_2": ("no_response", None)}


def mark_sent(db, prospect_id: int, step: str) -> None:
    db.execute("UPDATE prospect_messages SET sent_at=CURRENT_TIMESTAMP WHERE prospect_id=? AND step=?",
               (prospect_id, step))
    status, days = NEXT_AFTER[step]
    if step == "connection_note":
        status = "to_contact"  # waiting for them to accept; operator marks "connected"
    nxt = (date.today() + timedelta(days=days)).isoformat() if days else None
    db.execute("""UPDATE prospects SET status=CASE WHEN status IN ('replied','call_booked','proposal','client','not_interested')
                  THEN status ELSE ? END, next_action_at=?, updated_at=CURRENT_TIMESTAMP WHERE id=?""",
               (status, nxt, prospect_id))


def funnel(db) -> dict:
    rows = db.execute("SELECT segment, status, COUNT(*) n FROM prospects GROUP BY segment, status").fetchall()
    out: dict[str, dict] = {}
    for r in rows:
        out.setdefault(r["segment"], {})[r["status"]] = r["n"]
    summary = {}
    for seg, counts in out.items():
        total = sum(counts.values())
        contacted = sum(counts.get(s, 0) for s in ("connected", "messaged", "replied", "call_booked", "proposal", "client",
                                                   "not_interested", "no_response"))
        replied = sum(counts.get(s, 0) for s in ("replied", "call_booked", "proposal", "client", "not_interested"))
        calls = sum(counts.get(s, 0) for s in ("call_booked", "proposal", "client"))
        summary[seg] = {"total": total, "contacted": contacted, "replied": replied, "calls": calls,
                        "clients": counts.get("client", 0),
                        "reply_rate": round(100 * replied / contacted) if contacted else None}
    return summary


def due_today(db) -> list[dict]:
    today = date.today().isoformat()
    rows = db.execute(
        """SELECT * FROM prospects WHERE status NOT IN ('client','not_interested','no_response')
           AND ((next_action_at IS NOT NULL AND next_action_at <= ?) OR (status='researched'))
           ORDER BY COALESCE(score,0) DESC LIMIT 25""", (today,)).fetchall()
    return [dict(r) for r in rows]


def latest_snapshot(db, prospect_id: int):
    row = db.execute("SELECT * FROM prospect_snapshots WHERE prospect_id=? ORDER BY id DESC LIMIT 1",
                     (prospect_id,)).fetchone()
    if not row:
        return None
    s = dict(row)
    s["audit"] = loads(s.get("audit_data"), {})
    s["vis"] = loads(s.get("visibility_data"), {})
    return s
