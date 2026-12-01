"""Security regression tests: one or more per rule in docs/16-security.md.

Runs the app in PRODUCTION mode (the strict one). Run with: pytest -q
"""
import base64
import hashlib
import hmac
import os
import tempfile

# Configure production mode before the app is imported (settings are read at import time).
_tmp = tempfile.mkdtemp()
os.environ.update({
    "APP_ENV": "production",
    "ADMIN_USER": "admin",
    "ADMIN_PASSWORD": "correct-horse-battery-staple",
    "TURNSTILE_SITE_KEY": "test-site-key",
    "TURNSTILE_SECRET_KEY": "test-secret-key",
    "ALLOWED_HOSTS": "testserver",
    "DEMO_MODE": "0",
    "DB_PATH": os.path.join(_tmp, "test.db"),
    "PUBLIC_URL": "https://testserver",
})

import pytest  # noqa: E402
from fastapi.routing import APIRoute  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import auditor, config, security  # noqa: E402
from app.main import app, auth  # noqa: E402

BASE = "https://testserver"
AUTH = {"Authorization": "Basic " + base64.b64encode(b"admin:correct-horse-battery-staple").decode()}
SAME_ORIGIN = {"Origin": BASE}


@pytest.fixture()
def client(monkeypatch):
    security._hits.clear()

    async def captcha_ok(token, ip):  # real verification needs Cloudflare; covered separately below
        return token == "valid-token"
    monkeypatch.setattr(security, "verify_turnstile", captcha_ok)
    with TestClient(app, base_url=BASE) as c:
        yield c


def _client_id(client):
    r = client.post("/clients", headers=AUTH | SAME_ORIGIN, follow_redirects=False,
                    data={"name": "Acme", "brand": "Acme", "domain": "acme.example", "industry": "x"})
    assert r.status_code == 303
    return int(r.headers["location"].rsplit("/", 1)[1])


# ---------------------------------------------------------------- rule 2: every route checks auth
def test_every_non_public_route_requires_auth():
    missing = []
    for route in app.routes:
        if not isinstance(route, APIRoute) or route.path in security.PUBLIC_ROUTES:
            continue
        deps = [d.call for d in route.dependant.dependencies]
        if auth not in deps:
            missing.append(f"{sorted(route.methods)} {route.path}")
    assert not missing, f"Routes without auth: {missing}"


def test_admin_pages_reject_anonymous_and_wrong_password(client):
    for path in ["/app", "/app/leads", "/app/audit-log", "/clients/1", "/clients/1/report"]:
        assert client.get(path).status_code == 401, path
    bad = {"Authorization": "Basic " + base64.b64encode(b"admin:wrong").decode()}
    assert client.get("/app", headers=bad).status_code == 401
    assert client.get("/app", headers=AUTH).status_code == 200


def test_admin_fails_closed_without_password(client, monkeypatch):
    monkeypatch.setattr(config, "ADMIN_PASSWORD", "")
    assert client.get("/app").status_code == 503


# ---------------------------------------------------------------- rule 4: rate limiting (incl. brute force)
def test_login_brute_force_is_blocked(client):
    bad = {"Authorization": "Basic " + base64.b64encode(b"admin:guess").decode()}
    for _ in range(10):
        assert client.get("/app", headers=bad).status_code == 401
    assert client.get("/app", headers=AUTH).status_code == 429  # even correct creds wait 15 min


def test_free_check_rate_limit(client, monkeypatch):
    monkeypatch.setattr("app.main.run_audit", lambda url, public: {"url": url, "score": 50, "checks": []})
    form = {"website": "example.com", "email": "a@example.com", "cf-turnstile-response": "valid-token"}
    codes = [client.post("/check", data=form, headers=SAME_ORIGIN, follow_redirects=False).headers["location"]
             for _ in range(6)]
    assert codes[-1].startswith("/?error=rate")


def test_rate_limit_ignores_spoofed_forwarded_for(client, monkeypatch):
    monkeypatch.setattr("app.main.run_audit", lambda url, public: {"url": url, "score": 50, "checks": []})
    form = {"website": "example.com", "email": "a@example.com", "cf-turnstile-response": "valid-token"}
    for i in range(6):
        r = client.post("/check", data=form, follow_redirects=False,
                        headers=SAME_ORIGIN | {"X-Forwarded-For": f"10.0.0.{i}"})
    assert r.headers["location"].startswith("/?error=rate")


# ---------------------------------------------------------------- rule 11: CAPTCHA + honeypot on public forms
def test_public_forms_require_captcha(client):
    base = {"website": "example.com", "email": "a@example.com"}
    r = client.post("/check", data=base, headers=SAME_ORIGIN, follow_redirects=False)
    assert r.headers["location"].startswith("/?error=captcha")
    r = client.post("/contact", data={"email": "a@example.com"}, headers=SAME_ORIGIN, follow_redirects=False)
    assert "error=captcha" in r.headers["location"]


def test_honeypot_blocks_bots(client):
    r = client.post("/contact", headers=SAME_ORIGIN, follow_redirects=False,
                    data={"email": "a@example.com", "cf-turnstile-response": "valid-token", "company_url": "spam"})
    assert "error=captcha" in r.headers["location"]


@pytest.mark.anyio
async def test_turnstile_fails_closed_without_network(monkeypatch):
    monkeypatch.setattr(config, "TURNSTILE_SECRET_KEY", "x")
    monkeypatch.setattr(config, "IS_PRODUCTION", True)
    assert await security.verify_turnstile("", "1.2.3.4") is False


# ---------------------------------------------------------------- rule 3/5: never trust input, sanitise
def test_error_messages_are_never_reflected(client):
    r = client.get("/?error=<script>alert(1)</script>")
    assert "<script>alert(1)" not in r.text
    r = client.get("/?error=Your+account+is+suspended+call+555")
    assert "suspended" not in r.text


def test_invalid_inputs_rejected(client):
    r = client.post("/check", headers=SAME_ORIGIN, follow_redirects=False,
                    data={"website": "javascript:alert(1)", "email": "a@example.com", "cf-turnstile-response": "valid-token"})
    assert r.headers["location"].startswith("/?error=invalid")
    r = client.post("/check", headers=SAME_ORIGIN, data={"website": "x" * 301, "email": "a@b.co"})
    assert r.status_code == 422  # over max length


def test_lead_status_whitelist(client):
    r = client.post("/app/leads/1/status", data={"status": "<b>hacked</b>"}, headers=AUTH | SAME_ORIGIN)
    assert r.status_code == 400


# ---------------------------------------------------------------- rule 6: parameterised queries / injection
def test_sql_injection_in_token_is_inert(client):
    assert client.get("/check/' OR '1'='1").status_code == 404
    assert client.get("/check/abcdefghijklmnop' OR 1=1--").status_code == 404


# ---------------------------------------------------------------- rule 8: IDOR (unguessable public ids)
def test_public_results_need_unguessable_token(client):
    for guess in ["1", "2", "admin", "0000000000000000"]:
        assert client.get(f"/check/{guess}").status_code == 404


# ---------------------------------------------------------------- rule 7: CORS locked down + CSRF
def test_csrf_cross_site_admin_post_blocked(client):
    r = client.post("/clients", headers=AUTH | {"Origin": "https://evil.example"},
                    data={"name": "x", "brand": "x", "domain": "x.com"})
    assert r.status_code == 403


def test_no_wildcard_cors_anywhere(client):
    for path in ["/", "/t.js", "/check/xyz"]:
        assert client.get(path).headers.get("access-control-allow-origin") != "*"


def test_tracking_cors_only_for_client_domain(client):
    cid = _client_id(client)
    from app import revenue
    from app.db import get_db
    with get_db() as db:
        key = revenue.site_key(db, cid)
    evil = client.options(f"/t/{key}", headers={"Origin": "https://evil.example"})
    assert evil.status_code == 403
    good = client.options(f"/t/{key}", headers={"Origin": "https://www.acme.example"})
    assert good.status_code == 204 and good.headers["access-control-allow-origin"] == "https://www.acme.example"
    r = client.post(f"/t/{key}", json={"type": "visit", "source": "chatgpt"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.post(f"/t/{key}", json={"type": "visit", "source": "chatgpt"})  # no Origin in production
    assert r.status_code == 403
    r = client.post(f"/t/{key}", json={"type": "visit", "source": "chatgpt"}, headers={"Origin": "https://acme.example"})
    assert r.status_code == 204


# ---------------------------------------------------------------- rule 9: HTTPS everywhere
def test_http_redirects_to_https():
    with TestClient(app, base_url="http://testserver") as c:
        r = c.get("/", follow_redirects=False)
        assert r.status_code == 308 and r.headers["location"].startswith("https://")


def test_unknown_host_rejected(client):
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 400


# ---------------------------------------------------------------- rule 10: no debug surfaces in production
def test_api_docs_disabled(client):
    for path in ["/docs", "/redoc", "/openapi.json"]:
        assert client.get(path).status_code == 404, path


def test_unsafe_production_config_detected(monkeypatch):
    monkeypatch.setattr(config, "IS_PRODUCTION", True)
    monkeypatch.setattr(config, "ADMIN_PASSWORD", "short")
    monkeypatch.setattr(config, "DEMO_MODE", True)
    problems = " ".join(security.validate_config())
    assert "ADMIN_PASSWORD" in problems and "DEMO_MODE" in problems


# ---------------------------------------------------------------- rule 12: log admin actions
def test_admin_actions_and_failed_logins_are_logged(client):
    _client_id(client)
    client.get("/app", headers={"Authorization": "Basic " + base64.b64encode(b"admin:nope").decode()})
    from app.db import get_db
    with get_db() as db:
        actions = {r["action"] for r in db.execute("SELECT action FROM audit_log")}
    assert {"admin_action", "login_failed"} <= actions
    assert client.get("/app/audit-log", headers=AUTH).status_code == 200


# ---------------------------------------------------------------- rule 14: admin pages hidden
def test_admin_hidden_from_search_engines(client):
    assert "Disallow: /app" in client.get("/robots.txt").text
    r = client.get("/app", headers=AUTH)
    assert r.headers["x-robots-tag"] == "noindex, nofollow" and r.headers["cache-control"] == "no-store"
    import re
    home = client.get("/").text  # the public site never links to any admin area
    assert not re.search(r'href="(/app|/clients|/runs|/audits|/facts|/factchecks|/prompts)\b', home)


# ---------------------------------------------------------------- rule 18: security headers
def test_security_headers(client):
    h = client.get("/").headers
    assert "script-src 'self' https://challenges.cloudflare.com" in h["content-security-policy"]
    assert "unsafe-inline" not in h["content-security-policy"].split("script-src")[1].split(";")[0]
    assert "frame-ancestors 'none'" in h["content-security-policy"]
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"
    assert h["strict-transport-security"].startswith("max-age=")
    assert "referrer-policy" in h and "permissions-policy" in h


def test_templates_have_no_inline_handlers():
    import pathlib
    import re
    for f in pathlib.Path("app/templates").glob("*.html"):
        text = f.read_text()
        assert not re.search(r"\son(click|submit|change|load|error)=", text), f
        assert "<script>" not in text, f


# ---------------------------------------------------------------- rule 19: webhook signatures
def test_webhook_signature_verification():
    body, secret = b'{"event":"payment.captured"}', "whsec"
    good = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    assert security.verify_webhook_signature(secret, body, good)
    assert not security.verify_webhook_signature(secret, body, "0" * 64)
    assert not security.verify_webhook_signature(secret, body + b" ", good)
    assert not security.verify_webhook_signature("", body, good)


# ---------------------------------------------------------------- SSRF (never trust user-supplied URLs)
def test_ssrf_guard_blocks_internal_addresses():
    for url in ["http://127.0.0.1/", "http://169.254.169.254/latest/meta-data/", "http://localhost:8000/app"]:
        assert auditor.audit(url, public=True).get("error"), url


@pytest.fixture()
def anyio_backend():
    return "asyncio"
