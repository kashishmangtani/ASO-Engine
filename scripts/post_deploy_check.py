"""Post-deploy check (rule 17, production readiness item 21). Run after EVERY deploy:

    python scripts/post_deploy_check.py https://topnotchlisting.com

Checks the live site from the outside, security first, then that the site works for a visitor, and exits
non-zero if any check fails. scripts/deploy.sh rolls back to the previous version when it does.
"""
import sys

import httpx2 as httpx

# Django private and staff pages, plus the legacy FastAPI admin paths (gone on Django: 404).
ADMIN_PATHS = ["/app/", "/account/", "/staff/ai-spend/", "/app/leads", "/app/audit-log", "/clients/1"]
REQUIRED_HEADERS = {
    "strict-transport-security": "max-age=",
    "content-security-policy": "frame-ancestors 'none'",
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "",
}


TURNSTILE = "https://challenges.cloudflare.com"


def csp_sources(csp: str, directive: str) -> set[str]:
    """The exact sources a CSP directive allows (whole tokens, never substrings)."""
    for part in csp.split(";"):
        tokens = part.split()
        if tokens and tokens[0].lower() == directive:
            return set(tokens[1:])
    return set()


def main(base: str, client: httpx.Client | None = None) -> int:
    base = base.rstrip("/")
    if not base.startswith("https://"):
        print("Give the https:// address of the live site")
        return 2
    results = []

    def check(name, ok, detail=""):
        results.append(ok)
        print(f"{'PASS' if ok else 'FAIL'}  {name}{('  · ' + detail) if detail and not ok else ''}")

    with client or httpx.Client(timeout=20.0, follow_redirects=False) as c:
        r = c.get("http://" + base[len("https://"):] + "/")
        check("HTTP redirects to HTTPS", r.status_code in (301, 307, 308) and r.headers.get("location", "").startswith("https://"),
              f"status {r.status_code}")
        home = c.get(base + "/")
        check("Home page loads over HTTPS", home.status_code == 200, f"status {home.status_code}")
        for h, must in REQUIRED_HEADERS.items():
            v = home.headers.get(h, "")
            check(f"Header {h}", bool(v) and must in v, f"got {v!r}")
        csp = home.headers.get("content-security-policy", "")
        script_src = csp.split("script-src", 1)[1].split(";", 1)[0] if "script-src" in csp else ""
        check("CSP forbids inline scripts", "unsafe-inline" not in script_src, script_src)
        check("No server version banner", "uvicorn" not in home.headers.get("server", "").lower())
        for p in ["/docs", "/redoc", "/openapi.json"]:
            check(f"Debug surface {p} hidden", c.get(base + p).status_code == 404)
        for p in ADMIN_PATHS:
            r = c.get(base + p)
            to_sign_in = r.status_code == 302 and r.headers.get("location", "").startswith("/account/login/")
            check(f"Admin {p} requires login", r.status_code in (401, 403, 404) or to_sign_in, f"status {r.status_code}")
        robots = c.get(base + "/robots.txt").text
        check("robots.txt hides admin", "Disallow: /app" in robots)
        check("robots.txt hides staff pages", "Disallow: /staff/" in robots)
        check("No wildcard CORS on tracking script", c.get(base + "/t.js").headers.get("access-control-allow-origin") != "*")
        # Django site: a cross-site POST to a real form must be refused by CSRF protection (403).
        # Legacy FastAPI site: /clients needs admin login (401/403); on Django it does not exist (404).
        evil = c.post(base + "/contact", headers={"Origin": "https://evil.example", "Referer": "https://evil.example/"},
                      data={"name": "x", "email": "x@example.com"})
        check("Cross-site form POST blocked (CSRF)", evil.status_code == 403, f"status {evil.status_code}")
        legacy = c.post(base + "/clients", headers={"Origin": "https://evil.example"}, data={"name": "x"})
        check("Cross-site admin POST blocked", legacy.status_code in (401, 403, 404), f"status {legacy.status_code}")
        bad_host = c.get(base + "/", headers={"Host": "evil.example"})
        check("Unknown Host header rejected", bad_host.status_code in (400, 421, 403, 404), f"status {bad_host.status_code}")

        # ---- The site works for a visitor (no forms are submitted, nothing is bought or sent)
        health = c.get(base + "/healthz")
        check("Health check is ok", health.status_code == 200 and health.text.strip() == "ok",
              f"status {health.status_code}")
        page = home.text
        check("Free check form is on the home page", 'id="check-website"' in page, "no free-check field")
        check("Free check form has its CAPTCHA", "cf-turnstile" in page and TURNSTILE in csp_sources(csp, "script-src"),
              "Turnstile widget or its CSP source missing")
        check("Pricing is on the home page", 'id="pricing"' in page)
        login = c.get(base + "/account/login/")
        check("Sign-in page loads with CSRF protection",
              login.status_code == 200 and "csrfmiddlewaretoken" in login.text, f"status {login.status_code}")
        for p in ("/privacy", "/terms", "/refunds"):
            s = c.get(base + p).status_code
            check(f"Legal page {p} loads", s == 200, f"status {s}")

    failed = results.count(False)
    print(f"\n{len(results) - failed}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else ""))
