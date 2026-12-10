"""Security controls shared by the whole app. See docs/16-security.md for the rules they implement.

- validate_config(): refuse to start in production with an unsafe configuration
- security_middleware: HTTPS redirect, allowed hosts, CSRF origin check, security headers,
  admin no-index, admin action logging, failed-login rate limiting
- rate_limited(): per-feature, per-IP limits
- verify_turnstile(): CAPTCHA check for public forms
- verify_webhook_signature(): constant-time HMAC check for inbound webhooks
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import logging
import time
from collections import defaultdict, deque
from urllib.parse import urlparse

import httpx2 as httpx
from fastapi import Request
from fastapi.responses import PlainTextResponse, RedirectResponse, Response

from . import config
from .db import get_db

log = logging.getLogger("aso.security")

# Paths that are admin-only. Every route under these prefixes must require auth (enforced by tests).
ADMIN_PREFIXES = ("/app", "/clients", "/runs", "/audits", "/facts", "/factchecks", "/prompts")
# Public routes that are allowed to have no auth. Anything else must use Depends(auth).
PUBLIC_ROUTES = {"/", "/check", "/check/{token}", "/contact", "/t.js", "/t/{key}", "/robots.txt",
                 "/healthz", "/static", "/book", "/webhooks/cal"}
# Cross-site POSTs are expected here (tracking beacons from client websites, signed webhooks).
CSRF_EXEMPT_PREFIXES = ("/t/", "/webhooks/")

CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self' https://challenges.cloudflare.com",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src 'self' https://fonts.gstatic.com",
    "img-src 'self' data:",
    "connect-src 'self'",
    "frame-src https://challenges.cloudflare.com",
    "frame-ancestors 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "object-src 'none'",
])


# --------------------------------------------------------------------------- config
def validate_config() -> list[str]:
    """Return a list of problems; in production the app refuses to start if any exist."""
    problems = []
    if config.IS_PRODUCTION:
        if len(config.ADMIN_PASSWORD) < 12:
            problems.append("ADMIN_PASSWORD must be set to at least 12 characters")
        if not (config.TURNSTILE_SITE_KEY and config.TURNSTILE_SECRET_KEY):
            problems.append("TURNSTILE_SITE_KEY and TURNSTILE_SECRET_KEY are required (CAPTCHA on public forms)")
        if not config.ALLOWED_HOSTS:
            problems.append("ALLOWED_HOSTS must list the host names you serve on")
        if config.PUBLIC_URL and not config.PUBLIC_URL.startswith("https://"):
            problems.append("PUBLIC_URL must start with https://")
        if config.DEMO_MODE:
            problems.append("DEMO_MODE must be 0 in production")
        if config.CAL_BOOKING_URL and not re.match(r"^https://[a-z0-9.-]+\.[a-z]{2,}/[A-Za-z0-9_\-/]{1,200}$", config.CAL_BOOKING_URL):
            problems.append("CAL_BOOKING_URL must be an https link to your Cal.com event, e.g. https://cal.com/you/ai-audit")
        if config.CAL_BOOKING_URL and len(config.CAL_WEBHOOK_SECRET) < 24:
            problems.append("CAL_WEBHOOK_SECRET (24+ characters) is required so booked calls are verified (rule 19)")
    return problems


# --------------------------------------------------------------------------- rate limits
_hits: dict[tuple[str, str], deque] = defaultdict(deque)


def client_ip(request: Request) -> str:
    # Behind a trusted proxy (Render/Cloudflare) uvicorn's --proxy-headers sets request.client correctly.
    return request.client.host if request.client else "unknown"


def rate_limited(request: Request, limit: int, window: int = 3600, bucket: str = "default") -> bool:
    """Sliding-window limit per (bucket, IP). In memory: resets on restart (Phase 1: move to Postgres)."""
    q, now = _hits[(bucket, client_ip(request))], time.time()
    while q and now - q[0] > window:
        q.popleft()
    if len(q) >= limit:
        return True
    q.append(now)
    return False


def login_blocked(request: Request) -> bool:
    """True when this IP has failed admin login 10 times in 15 minutes."""
    q, now = _hits[("login-fail", client_ip(request))], time.time()
    while q and now - q[0] > 900:
        q.popleft()
    return len(q) >= 10


def record_login_failure(request: Request) -> None:
    _hits[("login-fail", client_ip(request))].append(time.time())


# --------------------------------------------------------------------------- CAPTCHA
async def verify_turnstile(token: str, ip: str) -> bool:
    """Verify a Cloudflare Turnstile token. Without keys (development only) the check is skipped."""
    if not config.TURNSTILE_SECRET_KEY:
        return not config.IS_PRODUCTION
    if not token or len(token) > 2048:
        return False
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.post("https://challenges.cloudflare.com/turnstile/v0/siteverify",
                                  data={"secret": config.TURNSTILE_SECRET_KEY, "response": token, "remoteip": ip})
            return bool(r.json().get("success"))
    except (httpx.HTTPError, ValueError):
        log.warning("Turnstile verification unavailable")
        return False  # fail closed


# --------------------------------------------------------------------------- webhooks
def verify_webhook_signature(secret: str, body: bytes, signature: str) -> bool:
    """HMAC-SHA256 hex signature check (Razorpay style), constant time. Use for every inbound webhook."""
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


# --------------------------------------------------------------------------- admin audit log
def _basic_user(request: Request) -> str:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("basic "):
        try:
            return base64.b64decode(header[6:]).decode("utf-8", "replace").split(":", 1)[0][:100]
        except ValueError:
            return "?"
    return ""


def audit(request: Request, action: str, status: int) -> None:
    try:
        with get_db() as db:
            db.execute("INSERT INTO audit_log (actor, ip, method, path, action, status) VALUES (?,?,?,?,?,?)",
                       (_basic_user(request) or "-", client_ip(request), request.method,
                        request.url.path[:300], action, status))
    except Exception:  # logging must never break a request
        log.exception("audit log write failed")


def is_admin_path(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in ADMIN_PREFIXES)


# --------------------------------------------------------------------------- middleware
def _same_origin(request: Request) -> bool:
    """CSRF defence: state-changing requests must come from our own pages."""
    source = request.headers.get("origin") or request.headers.get("referer")
    if not source:
        # Browsers always send Origin on cross-site POSTs; a missing header means a non-browser client.
        return not config.IS_PRODUCTION
    host = request.headers.get("host", "")
    return urlparse(source).netloc == host


async def security_middleware(request: Request, call_next):
    path = request.url.path

    # Allowed hosts (stops Host-header attacks)
    if config.ALLOWED_HOSTS:
        host = request.headers.get("host", "").split(":")[0]
        if host not in config.ALLOWED_HOSTS:
            return PlainTextResponse("Invalid host", status_code=400)

    # HTTPS everywhere: redirect plain HTTP in production (behind the proxy, scheme comes from X-Forwarded-Proto)
    if config.IS_PRODUCTION and request.url.scheme != "https" and path != "/healthz":
        return RedirectResponse(str(request.url.replace(scheme="https")), status_code=308)

    unsafe = request.method in ("POST", "PUT", "PATCH", "DELETE")
    if unsafe and not path.startswith(CSRF_EXEMPT_PREFIXES) and not _same_origin(request):
        if is_admin_path(path):
            audit(request, "csrf_blocked", 403)
        return PlainTextResponse("Cross-site request blocked", status_code=403)

    admin = is_admin_path(path)
    if admin and login_blocked(request):
        return PlainTextResponse("Too many failed sign-in attempts. Try again in 15 minutes.", status_code=429)

    response: Response = await call_next(request)

    if admin:
        if response.status_code == 401 and request.headers.get("authorization"):
            record_login_failure(request)
            audit(request, "login_failed", 401)
        elif unsafe and response.status_code < 400:
            audit(request, "admin_action", response.status_code)
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        response.headers["Cache-Control"] = "no-store"

    # Security headers on every response
    h = response.headers
    h.setdefault("Content-Security-Policy", CSP)
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()")
    h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    if config.IS_PRODUCTION:
        h.setdefault("Strict-Transport-Security", "max-age=63072000; includeSubDomains; preload")
    return response


ROBOTS_TXT = "User-agent: *\n" + "".join(f"Disallow: {p}\n" for p in ADMIN_PREFIXES) + "Disallow: /check/\n"
