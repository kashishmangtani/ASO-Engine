"""CAPTCHA (Cloudflare Turnstile) and honeypot checks for public forms (rule 11)."""
import logging

import httpx2 as httpx
from django.conf import settings

log = logging.getLogger("topnotch.security")
SITEVERIFY = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


def client_ip(request) -> str:
    # Uvicorn's --proxy-headers sets REMOTE_ADDR from the trusted proxy.
    return request.META.get("REMOTE_ADDR", "unknown")


def verify_turnstile(token: str, ip: str) -> bool:
    """Verify a Turnstile token server-side. Without keys the check is skipped outside production only."""
    if not settings.TURNSTILE_SECRET_KEY:
        return not settings.IS_PRODUCTION
    if not token or len(token) > 2048:
        return False
    try:
        r = httpx.post(SITEVERIFY, timeout=10.0,
                       data={"secret": settings.TURNSTILE_SECRET_KEY, "response": token, "remoteip": ip})
        return bool(r.json().get("success"))
    except (httpx.HTTPError, ValueError):
        log.warning("Turnstile verification unavailable")
        return False  # fail closed


def is_human(request, form) -> bool:
    if (form.cleaned_data.get("company_url") or "").strip():
        return False
    return verify_turnstile(request.POST.get("cf-turnstile-response", ""), client_ip(request))
