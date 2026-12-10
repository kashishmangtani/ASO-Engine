"""The 3D landing page: self-hosted assets only, readable without JavaScript, public forms intact."""
import pathlib
import re

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app, base_url="https://testserver")
STATIC = pathlib.Path("app/static")


def test_landing_scripts_are_self_hosted():
    html = client.get("/").text
    srcs = re.findall(r'<script[^>]*src="([^"]+)"', html)
    assert "/static/landing3d.js" in srcs and "/static/landing.js" in srcs
    for s in srcs:  # only our origin, plus Cloudflare Turnstile (rule 11)
        assert s.startswith("/static/") or s.startswith("https://challenges.cloudflare.com/"), s
    for s in srcs:
        if s.startswith("/static/"):
            assert client.get(s).status_code == 200, s


def test_landing_story_and_forms_present():
    html = client.get("/").text
    assert "best dermatologist in Boston" in html
    for anchor in ("chat", "net", "ring", "pillar-0", "step-2", "chart-end", "caret"):
        assert f'data-anchor="{anchor}"' in html
    # the free check keeps its CAPTCHA, honeypot and length limits
    form = html.split('action="/check"')[1].split("</form>")[0]
    assert "cf-turnstile" in form and 'name="company_url"' in form
    assert 'maxlength="300"' in form and 'maxlength="254"' in form
    assert "ChatGPT" not in html.split('id="hero-chat"')[1].split("</figure>")[0]  # the AI in the video is unnamed


def test_tokens_copy_matches_design_source():
    assert (STATIC / "tokens.css").read_text() == pathlib.Path("design/tokens.css").read_text()


def test_vendor_libraries_pinned_and_documented():
    readme = (STATIC / "vendor" / "README.md").read_text()
    for f in ("three.module.min.js", "gsap.min.js", "ScrollTrigger.min.js", "lenis.min.js"):
        assert (STATIC / "vendor" / f).exists() and f in readme


def test_static_js_is_compressed():
    r = client.get("/static/vendor/three.module.min.js", headers={"accept-encoding": "gzip"})
    assert r.headers.get("content-encoding") == "gzip"


def test_landing_js_never_uses_eval_or_inner_html():
    for f in ("landing.js", "landing3d.js"):
        src = (STATIC / f).read_text()
        assert "eval(" not in src and "innerHTML" not in src and "new Function" not in src, f
