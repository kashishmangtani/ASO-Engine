"""The "Missing" poster hero on the landing page."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def client():
    return TestClient(app, base_url="https://testserver")


def test_landing_has_poster_hero(client):
    r = client.get("/")
    assert r.status_code == 200
    html = r.text
    assert "data-poster-hero" in html
    assert '<script src="/static/poster-hero.js"></script>' in html
    assert re.search(r'<input id="poster-name" maxlength="28"', html)
    assert 'id="check-name"' in html          # the hero passes the name to the free check
    assert html.count("<h1") == 1
    assert "Illustration" in html             # no claim is presented as real data
    # the hero video and page never name a specific AI product in the poster
    hero = html.split("data-poster-hero", 1)[1].split("</header>", 1)[0]
    assert not re.search(r"ChatGPT|Gemini|Perplexity|Claude", hero)


def test_how_it_works_follows_the_hero(client):
    html = client.get("/").text
    assert html.index('id="how"') < html.index("The evidence") < html.index('id="check"')


@pytest.mark.parametrize("path,ctype", [
    ("/static/poster-hero.js", "javascript"),
    ("/static/poster-hero.css", "text/css"),
    ("/static/wall.css", "text/css"),
    ("/static/wall.js", "javascript"),
    ("/static/wall.svg", "image/svg+xml"),
    ("/static/paper.svg", "image/svg+xml"),
    ("/static/wall-blotch.svg", "image/svg+xml"),
    ("/static/fonts/Archivo-normal.woff2", "font/woff2"),
    ("/static/fonts/SpecialElite-normal.woff2", "font/woff2"),
    ("/static/fonts/Newsreader-normal.woff2", "font/woff2"),
    ("/static/fonts/Newsreader-italic.woff2", "font/woff2"),
])
def test_poster_assets_are_self_hosted(client, path, ctype):
    r = client.get(path)
    assert r.status_code == 200 and ctype in r.headers["content-type"]


@pytest.mark.parametrize("name", ["poster-hero.js", "wall.js"])
def test_public_scripts_never_write_html(name):
    js = (ROOT / "app/static" / name).read_text()
    assert "innerHTML" not in js and "outerHTML" not in js and "insertAdjacentHTML" not in js
    assert "eval(" not in js and "document.write" not in js


def _vars(css):
    return dict(re.findall(r"(--poster-[\w-]+|--font-poster-[\w-]+):\s*([^;]+);", css))


def test_poster_tokens_match_design_tokens():
    design = _vars((ROOT / "design/tokens.css").read_text())
    app_css = _vars((ROOT / "app/static/wall.css").read_text())
    assert design, "poster tokens missing from design/tokens.css"
    assert app_css == design


def test_public_css_has_no_stray_colours():
    wall = (ROOT / "app/static/wall.css").read_text().split("@font-face", 1)[1]   # after the mirrored token block
    hero = (ROOT / "app/static/poster-hero.css").read_text()
    for css in (wall, hero):
        assert not re.findall(r"#[0-9A-Fa-f]{3,8}\b", css)


def test_every_section_is_pinned_paper(client):
    html = client.get("/").text
    main = html.split("<main>", 1)[1].split("</main>", 1)[0]
    assert main.count("data-pin=") >= 9            # cards, evidence, case file, slip, price tags, notice, contact
    assert 'data-follow-tab' in html and 'href="#check"' in html
    assert '<script src="/static/wall.js"></script>' in html.split("</head>", 1)[0]
    # forms keep their security fields
    assert html.count('class="hp"') == 2 and html.count("cf-turnstile") >= 2


@pytest.mark.parametrize("score,stamp", [(30, "Still missing"), (60, "Partly visible"), (90, "Found")])
def test_check_result_is_a_stamped_case_report(client, score, stamp):
    import json
    import secrets

    from app.db import get_db, init_db
    init_db()
    token = secrets.token_urlsafe(16)
    data = {"url": "https://example.com", "score": score, "bots": {"GPTBot": score > 50},
            "checks": [{"name": "Schema", "category": "Structure", "passed": False, "weight": 3,
                        "detail": "<b>none</b>", "fix": "Add schema"}]}
    with get_db() as db:
        db.execute("INSERT INTO leads (token, name, email, website, source, score, audit_data) VALUES (?,?,?,?,?,?,?)",
                   (token, "Back Bay <Derm>", "a@example.com", "example.com", "free-check", score, json.dumps(data)))
    r = client.get(f"/check/{token}")
    assert r.status_code == 200
    assert stamp in r.text and "wall.css" in r.text
    assert "Back Bay &lt;Derm&gt;" in r.text and "<b>none</b>" not in r.text     # autoescaped


def test_check_result_charts_every_check_as_a_question(client):
    import json
    import secrets

    from app.auditor import CHECK_QUESTIONS
    from app.db import get_db, init_db
    init_db()
    token = secrets.token_urlsafe(16)
    names = list(CHECK_QUESTIONS)
    checks = [{"name": n, "category": "Crawler access" if i < 4 else "Content", "passed": i % 2 == 0,
               "weight": 5, "detail": "d", "fix": "f"} for i, n in enumerate(names)]
    data = {"url": "https://example.com", "score": 50, "bots": {}, "checks": checks}
    with get_db() as db:
        db.execute("INSERT INTO leads (token, name, email, website, source, score, audit_data) VALUES (?,?,?,?,?,?,?)",
                   (token, "Q", "q@example.com", "example.com", "free-check", 50, json.dumps(data)))
    html = client.get(f"/check/{token}").text
    for q in CHECK_QUESTIONS.values():
        assert q in html
    assert html.count('class="q-item"') == len(names) == 17
    assert html.count("seg seg--pass") == 9 + 1 and html.count("seg seg--fail") == 8 + 1   # segments + legend key
    assert "<b>10</b>/20 pts" in html          # Crawler access: checks 0 and 2 passed of 4, 5 pts each
    assert f"You answered yes to 9 of {len(names)}" in html
