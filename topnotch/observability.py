"""Structured logs (production readiness item 31): one JSON object per line, a request ID on every line,
one summary line per request, and secrets and emails blanked out before anything is written.

- RequestLogMiddleware gives each request an ID (the incoming X-Request-ID if it looks safe, otherwise a new
  one), sends it back as X-Request-ID, and logs method, path (never the query string), status, duration and
  the signed-in user's numeric ID. Health checks are not logged (Docker polls them all day).
- Background jobs carry the ID of the request that queued them (topnotch/celery.py), so one ID follows a
  paid report from the click to the email.
- ContextFilter adds request_id and user_id to every record; ScrubFilter blanks emails, bearer tokens,
  API keys and key=value secrets in the message, and the formatters do the same to tracebacks.
"""
import contextvars
import logging
import re
import time
import uuid

from pythonjsonlogger.json import JsonFormatter as _JsonFormatter

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="")
user_id_var: contextvars.ContextVar[int | None] = contextvars.ContextVar("user_id", default=None)

REQUEST_ID_HEADER = "X-Request-ID"
SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
QUIET_PATHS = ("/healthz", "/readyz", "/static/", "/favicon.ico")

REDACTED = "[redacted]"
_SCRUBBERS = (
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"), "Bearer " + REDACTED),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), REDACTED),                       # Anthropic and similar API keys
    (re.compile(r"\brzp_(?:live|test)_[A-Za-z0-9]{8,}"), REDACTED),           # Razorpay key IDs
    (re.compile(r"https://[A-Za-z0-9]+@[A-Za-z0-9.-]*sentry\.io/\d+"), REDACTED),  # a Sentry DSN
    (re.compile(r"(?i)\b(authorization|password|passwd|secret|token|api[_-]?key|dsn|cookie)"
                r"(\s*[=:]\s*)(['\"]?)[^\s'\",;&]+"), r"\1\2\3" + REDACTED),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[email]"),
)


def scrub(text: str) -> str:
    for pattern, replacement in _SCRUBBERS:
        text = pattern.sub(replacement, text)
    return text


def new_request_id() -> str:
    return uuid.uuid4().hex


class ContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(record, "request_id", None):
            record.request_id = request_id_var.get()
        if getattr(record, "user_id", None) is None:
            record.user_id = user_id_var.get()
        return True


class ScrubFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 (a badly formatted log call must still be logged)
            message = str(record.msg)
        if not hasattr(record, "log_template"):
            record.log_template = str(record.msg)   # the alert throttle groups by template, not by values
        record.msg, record.args = scrub(message), None
        return True


# Extra fields never written: Django attaches the whole request (its repr includes the query string), and the
# template is only for the alert throttle.
DROPPED_FIELDS = {"request", "log_template"}


def _scrub_value(value):
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, dict):
        return {k: _scrub_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub_value(v) for v in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return scrub(str(value))


class JsonFormatter(_JsonFormatter):
    def formatException(self, ei) -> str:  # noqa: N802 (logging's name)
        return scrub(super().formatException(ei))

    def process_log_record(self, log_data):
        return {key: _scrub_value(value) for key, value in log_data.items() if key not in DROPPED_FIELDS}


class TextFormatter(logging.Formatter):
    def formatException(self, ei) -> str:  # noqa: N802 (logging's name)
        return scrub(super().formatException(ei))


request_log = logging.getLogger("topnotch.request")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
PATH_MAX = 200


def logged_path(request) -> str:
    """The URL pattern, not the real path: report and reset links carry secret tokens in the path (rule 8).
    Unmatched paths (404s) are logged as sent, cut short and without control characters."""
    match = getattr(request, "resolver_match", None)
    if match is not None and match.route:
        return "/" + match.route.lstrip("^").rstrip("$")
    return _CONTROL.sub("?", request.path)[:PATH_MAX]


class RequestLogMiddleware:
    """First in MIDDLEWARE, so redirects and errors from later middleware are logged and carry the ID."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.headers.get(REQUEST_ID_HEADER, "")
        request_id = incoming if SAFE_REQUEST_ID.match(incoming) else new_request_id()
        request.request_id = request_id
        id_token = request_id_var.set(request_id)
        user_token = user_id_var.set(None)
        started = time.perf_counter()
        status = 500
        try:
            response = self.get_response(request)
            status = response.status_code
            response[REQUEST_ID_HEADER] = request_id
            return response
        finally:
            user = getattr(request, "user", None)
            if user is not None and getattr(user, "is_authenticated", False):
                user_id_var.set(user.pk)
            if not request.path.startswith(QUIET_PATHS):
                path = logged_path(request)
                request_log.info("%s %s %s", request.method, path, status, extra={
                    "method": request.method, "path": path, "status": status,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                })
            user_id_var.reset(user_token)
            request_id_var.reset(id_token)
