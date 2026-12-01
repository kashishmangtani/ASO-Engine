"""Post-deploy security review (rule 17). Run after EVERY deploy:

    python scripts/post_deploy_check.py https://app.yourdomain.com

Checks the live site from the outside and exits non-zero if any check fails.
"""
import sys

import httpx2 as httpx

ADMIN_PATHS = ["/app", "/app/leads", "/app/audit-log", "/clients/1"]
REQUIRED_HEADERS = {
    "strict-transport-security": "max-age=",
    "content-security-policy": "frame-ancestors 'none'",
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "",
}


def main(base: str) -> int:
    base = base.rstrip("/")
    if not base.startswith("https://"):
        print("Give the https:// address of the live site")
        return 2
    results = []

    def check(name, ok, detail=""):
        results.append(ok)
        print(f"{'PASS' if ok else 'FAIL'}  {name}{('  · ' + detail) if detail and not ok else ''}")

    with httpx.Client(timeout=20.0, follow_redirects=False) as c:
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
            s = c.get(base + p).status_code
            check(f"Admin {p} requires login", s in (401, 403, 404), f"status {s}")
        check("robots.txt hides admin", "Disallow: /app" in c.get(base + "/robots.txt").text)
        check("No wildcard CORS on tracking script", c.get(base + "/t.js").headers.get("access-control-allow-origin") != "*")
        evil = c.post(base + "/clients", headers={"Origin": "https://evil.example"}, data={"name": "x"})
        check("Cross-site admin POST blocked", evil.status_code in (401, 403), f"status {evil.status_code}")
        bad_host = c.get(base + "/", headers={"Host": "evil.example"})
        check("Unknown Host header rejected", bad_host.status_code in (400, 421, 403, 404), f"status {bad_host.status_code}")

    failed = results.count(False)
    print(f"\n{len(results) - failed}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else ""))
