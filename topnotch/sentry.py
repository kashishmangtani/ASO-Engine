"""Error tracking with Sentry (production readiness item 32): grouped errors, release and environment tags,
and a 10% sample of request and job timings. Off unless SENTRY_DSN is set.

Privacy (DPDP Act / GDPR): Sentry receives no personal data.
- data_collection turns off user details, cookies, headers, query strings, request bodies, database query
  values, AI prompts and replies, and local variables in stack frames.
- before_send / before_breadcrumb then blank emails, keys and tokens in whatever text is left (messages,
  exception values, breadcrumbs) with the same scrubber the logs use, and drop the request URL's query string.
- Every event carries the request ID, so a Sentry issue can be matched to the JSON log lines.
"""
import os

from django.core.exceptions import ImproperlyConfigured

from .observability import _scrub_value, request_id_var, scrub

DATA_COLLECTION = {
    "user_info": False,
    "cookies": {"mode": "off"},
    "http_headers": {"request": {"mode": "off"}},
    "http_bodies": [],
    "url_query_params": {"mode": "off"},
    "gen_ai": {"inputs": False, "outputs": False},
    "mcp": {"inputs": False, "outputs": False},
    "database_query_data": False,
    "stack_frame_variables": False,
}


def _scrub_request(request: dict) -> None:
    for key in ("data", "cookies", "headers", "env", "query_string"):
        request.pop(key, None)
    if isinstance(request.get("url"), str):
        request["url"] = scrub(request["url"].split("?", 1)[0])


def before_send(event, hint=None):
    event.pop("user", None)
    if isinstance(event.get("request"), dict):
        _scrub_request(event["request"])
    for key in ("message", "logentry", "extra", "contexts"):
        if key in event:
            event[key] = _scrub_value(event[key])
    for exception in (event.get("exception") or {}).get("values") or []:
        if isinstance(exception.get("value"), str):
            exception["value"] = scrub(exception["value"])
    for crumb in (event.get("breadcrumbs") or {}).get("values") or []:
        before_breadcrumb(crumb)
    request_id = request_id_var.get()
    if request_id:
        event.setdefault("tags", {})["request_id"] = request_id
    return event


def before_breadcrumb(crumb, hint=None):
    for key in ("message", "data"):
        if key in crumb:
            crumb[key] = _scrub_value(crumb[key])
    return crumb


def traces_rate() -> float:
    try:
        rate = float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.1"))
    except ValueError:
        raise ImproperlyConfigured("SENTRY_TRACES_SAMPLE_RATE must be a number from 0 to 1, e.g. 0.1") from None
    if not 0 <= rate <= 1:
        raise ImproperlyConfigured("SENTRY_TRACES_SAMPLE_RATE must be from 0 to 1")
    return rate


def init(dsn: str, environment: str, release: str) -> bool:
    if not dsn:
        return False
    if not dsn.startswith("https://"):
        raise ImproperlyConfigured("SENTRY_DSN must start with https:// (rule 9)")
    import sentry_sdk
    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        release=release or None,
        data_collection=DATA_COLLECTION,
        max_request_body_size="never",
        traces_sample_rate=traces_rate(),
        before_send=before_send,
        before_breadcrumb=before_breadcrumb,
    )
    return True
