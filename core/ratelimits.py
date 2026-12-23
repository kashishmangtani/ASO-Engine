"""Rate limits (rule 4, checklist item 4): one way to check a limit, and one way to answer when it is hit.

Every limited view calls `limit(...)`. When the limit is exceeded it returns a 429 response with a `Retry-After`
header (seconds until the window resets) and a plain, branded page. allauth's own limits (sign-in, sign-up,
password reset, emailed codes) come through `handler429` below.
"""
from django.shortcuts import render
from django_ratelimit.core import get_usage

DEFAULT_MESSAGE = "Too many attempts. Please wait a little and try again."

# allauth doesn't say how long its limit lasts, so Retry-After comes from the window of the limit that applies
# to each page (ACCOUNT_RATE_LIMITS in topnotch/settings.py).
ALLAUTH_RETRY_AFTER = {
    "account_login": 300,                    # failed sign-ins: 5 per 5 minutes per email
    "account_signup": 3600,                  # 10 per hour per IP
    "account_reset_password": 3600,          # 3 per hour per email
    "account_request_login_code": 900,       # 3 per 15 minutes per email
    "account_confirm_login_code": 900,
    "account_email_verification_sent": 10,   # resend: 1 per 10 seconds
}


def too_many_requests(request, retry_after: int, message: str = DEFAULT_MESSAGE):
    retry_after = max(1, int(retry_after))
    minutes = max(1, round(retry_after / 60))
    response = render(request, "429.html", {"message": message, "minutes": minutes}, status=429)
    response["Retry-After"] = str(retry_after)
    response["Cache-Control"] = "no-store"
    return response


def limit(request, group: str, rate: str, key="ip", method="POST", message: str = DEFAULT_MESSAGE):
    """Count this request against `group`; return a 429 response if over the limit, otherwise None."""
    usage = get_usage(request, group=group, key=key, rate=rate, method=method, increment=True)
    if usage is None or not usage["should_limit"]:
        return None
    return too_many_requests(request, usage["time_left"], message)


def handler429(request, exception=None):
    """allauth's rate-limit response (it calls ROOT_URLCONF.handler429)."""
    match = getattr(request, "resolver_match", None)
    retry_after = ALLAUTH_RETRY_AFTER.get(match.url_name if match else "", 60)
    return too_many_requests(request, retry_after)
