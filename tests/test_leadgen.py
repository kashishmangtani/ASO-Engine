"""Lead generator: validation, upload checks (rule 16), scoring, drafts, and admin-only routes."""
import base64

import pytest
from fastapi.testclient import TestClient

from app import leadgen, security
from app.engines import EngineAnswer
from app.main import app

BASE = "https://testserver"
AUTH = {"Authorization": "Basic " + base64.b64encode(b"admin:correct-horse-battery-staple").decode()}
H = AUTH | {"Origin": BASE}


@pytest.fixture()
def client():
    security._hits.clear()
    with TestClient(app, base_url=BASE) as c:
        yield c


def _add(client, **kw):
    data = {"segment": "doctors", "name": "Asha Rao", "company": "Smile Dental", "title": "Dentist",
            "website": "smiledental.example", "city": "Pune", "country": "India", "specialty": "dentist"} | kw
    return client.post("/app/leadgen/prospects", data=data, headers=H, follow_redirects=False)


# ---------------------------------------------------------------- segments
def test_requested_segments_and_india():
    for seg in ["saas", "doctors", "investment_banks", "travel_agencies", "accountants"]:
        assert seg in leadgen.SEGMENTS
        assert len(leadgen.SEGMENTS[seg]["questions"]) >= 3
    assert "India" in leadgen.TARGET_COUNTRIES and "United States" in leadgen.TARGET_COUNTRIES
    assert "India" in leadgen.SEGMENTS["doctors"]["compliance"]


def test_questions_fill_specialty_and_city():
    qs = leadgen.questions_for({"segment": "doctors", "specialty": "dermatologist", "city": "Mumbai"})
    assert qs[0] == "Who is the best dermatologist in Mumbai?" and len(qs) == 3


# ---------------------------------------------------------------- validation
def test_clean_prospect_validation():
    ok, err = leadgen.clean_prospect({"name": "A", "company": "B", "website": "b.com"}, "saas")
    assert not err and ok["website"] == "https://b.com"
    assert leadgen.clean_prospect({"name": "A", "company": "B"}, "nope")[1] == "Unknown segment"
    assert leadgen.clean_prospect({"name": "", "company": "B"}, "saas")[1]
    assert leadgen.clean_prospect({"name": "A", "company": "B", "website": "javascript:alert(1)"}, "saas")[1]
    assert leadgen.clean_prospect({"name": "A", "company": "B", "linkedin_url": "https://evil.example/in/x"}, "saas")[1]
    assert not leadgen.clean_prospect({"name": "A", "company": "B", "linkedin_url": "https://www.linkedin.com/in/asha-rao"}, "saas")[1]


# ---------------------------------------------------------------- rule 16: upload checks
def test_csv_upload_type_and_content_checks():
    good = b"name,company,website,city,country,specialty\nRavi Shah,Shah & Co,shahco.example,Mumbai,India,accountant for startups\n"
    rows, errors = leadgen.parse_csv(good, "list.csv", "text/csv", "accountants")
    assert len(rows) == 1 and not errors
    assert leadgen.parse_csv(good, "list.xlsx", "text/csv", "accountants")[1] == ["Only .csv files are accepted"]
    assert leadgen.parse_csv(good, "list.csv", "image/png", "accountants")[1] == ["The file is not a CSV"]
    assert "not plain-text" in leadgen.parse_csv(b"PK\x03\x04zip", "list.csv", "text/csv", "saas")[1][0]
    assert "larger than 1 MB" in leadgen.parse_csv(b"a" * 1_000_001, "x.csv", "text/csv", "saas")[1][0]
    assert "UTF-8" in leadgen.parse_csv(b"name,company\n\xff\xfe\xfa,x\n", "x.csv", "text/csv", "saas")[1][0]
    assert "columns" in leadgen.parse_csv(b"foo,bar\n1,2\n", "x.csv", "text/csv", "saas")[1][0]


def test_csv_import_route(client):
    csv_bytes = (b"name,company,website,city,country,specialty\n"
                 b"Neha Kapoor,SkinFirst,skinfirst.example,Delhi,India,dermatologist\n"
                 b"Bad Row,,x.example,,,\n")
    r = client.post("/app/leadgen/import", headers=H, data={"segment": "doctors"},
                    files={"file": ("list.csv", csv_bytes, "text/csv")})
    assert r.status_code == 200 and "1 added" in r.text and "Row 3" in r.text
    r = client.post("/app/leadgen/import", headers=H, data={"segment": "doctors"},
                    files={"file": ("evil.html", b"<script>", "text/html")})
    assert "Only .csv files are accepted" in r.text


# ---------------------------------------------------------------- scoring + drafts
def test_lead_score_rewards_fit_and_gap():
    p = {"segment": "saas", "website": "https://x.com", "title": "Head of Marketing", "country": "United Kingdom"}
    hot = leadgen.lead_score(p, {"score": 40}, {"asked": 6, "mentioned": 0, "top_named": ["A", "B"]})
    cold = leadgen.lead_score(p | {"title": "", "country": "Mars"}, {"score": 90}, {"asked": 6, "mentioned": 6, "top_named": []})
    assert hot == 100 and cold == 20 and leadgen.tier(hot) == "hot" and leadgen.tier(cold) == "cool"


def test_template_drafts_are_honest_and_short():
    p = {"segment": "travel_agencies", "name": "Kiran Mehta", "company": "Wild Trails", "city": "Nairobi"}
    vis = {"asked": 3, "mentioned": 0, "top_named": ["Safari Co"], "answers": [{"question": "Who organises the best safaris?"}]}
    d = leadgen.template_messages(p, vis, {"blocked_bots": ["GPTBot"]})
    assert set(d) == set(leadgen.STEPS)
    assert len(d["connection_note"]) <= 300 and d["connection_note"].startswith("Hi Kiran")
    assert "Safari Co" in d["message_1"] and "GPTBot" in d["follow_up_1"]
    assert "guarantee" not in " ".join(d.values()).lower()


# ---------------------------------------------------------------- routes
def test_leadgen_requires_auth(client):
    assert client.get("/app/leadgen").status_code == 401
    assert client.post("/app/leadgen/prospects", data={"segment": "saas"}, headers={"Origin": BASE}).status_code == 401
    assert client.get("/app/leadgen", headers=AUTH).headers["x-robots-tag"] == "noindex, nofollow"


def test_add_research_draft_send_flow(client, monkeypatch):
    r = _add(client)
    assert r.status_code == 303
    pid = int(r.headers["location"].split("/")[-1].split("?")[0])
    assert _add(client).headers["location"].endswith("msg=duplicate")

    # research: no network; fake audit + one fake engine that names competitors but not the prospect
    monkeypatch.setattr(leadgen, "run_audit", lambda url, public: {
        "url": url, "score": 41, "bots": {"GPTBot": False}, "checks": [
            {"name": "Structured data", "passed": False, "weight": 10, "fix": "Add JSON-LD."}]})
    monkeypatch.setattr(leadgen, "available_engines", lambda *a: {
        "chatgpt": lambda q: EngineAnswer("chatgpt", "1. **Bright Smiles** - great\n2. **City Dental** - good", [])})
    leadgen.run_snapshot(pid)
    page = client.get(f"/app/leadgen/prospects/{pid}", headers=AUTH).text
    assert "Named in <b>0 of 3</b>" in page and "Bright Smiles" in page and "Compliance" in page

    r = client.post(f"/app/leadgen/prospects/{pid}/drafts", headers=H, follow_redirects=False)
    assert r.status_code == 303
    from app.db import get_db
    with get_db() as db:
        drafts = {m["step"]: m["draft"] for m in db.execute("SELECT * FROM prospect_messages WHERE prospect_id=?", (pid,))}
        assert "Bright Smiles" in drafts["message_1"]
    client.post(f"/app/leadgen/prospects/{pid}/messages/connection_note", headers=H,
                data={"draft": drafts["connection_note"], "action": "sent"})
    with get_db() as db:
        p = db.execute("SELECT status, next_action_at, score FROM prospects WHERE id=?", (pid,)).fetchone()
        assert p["status"] == "to_contact" and p["next_action_at"] and p["score"] >= 70

    # sent messages are never overwritten by a redraft
    client.post(f"/app/leadgen/prospects/{pid}/drafts", headers=H)
    with get_db() as db:
        row = db.execute("SELECT draft, sent_at FROM prospect_messages WHERE prospect_id=? AND step='connection_note'", (pid,)).fetchone()
        assert row["sent_at"] and row["draft"] == drafts["connection_note"]

    r = client.post(f"/app/leadgen/prospects/{pid}/convert", headers=H, follow_redirects=False)
    assert r.headers["location"].startswith("/clients/")


def test_whitelists_and_csrf(client):
    pid = int(_add(client, name="Omar Ali", company="Gulf Ventures", segment="investment_banks").headers["location"].split("/")[-1].split("?")[0])
    assert client.post(f"/app/leadgen/prospects/{pid}/update", headers=H, data={"status": "hacked"}).status_code == 400
    assert client.post(f"/app/leadgen/prospects/{pid}/messages/evil", headers=H, data={"draft": "x"}).status_code == 400
    assert client.post(f"/app/leadgen/prospects/{pid}/update", headers=H,
                       data={"status": "replied", "next_action_at": "2026-13-99"}).status_code == 400
    assert client.post(f"/app/leadgen/prospects/{pid}/update", headers=H,
                       data={"status": "replied", "next_action_at": "2026-12-09'; DROP"}).status_code == 422
    r = client.post(f"/app/leadgen/prospects/{pid}/delete", headers=AUTH | {"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_greeting_names():
    assert leadgen.greeting_name("Dr. Neha Kapoor") == "Dr. Kapoor"
    assert leadgen.greeting_name("Dr Neha Kapoor") == "Dr. Kapoor"
    assert leadgen.greeting_name("Mr. Ravi Shah") == "Ravi"
    assert leadgen.greeting_name("CA Rahul Verma") == "Rahul"
    assert leadgen.greeting_name("Priya Nair") == "Priya"
    assert leadgen.greeting_name("") == "there"
