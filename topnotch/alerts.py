"""Email alerts for errors (go-live hardening): the owner hears about problems without reading logs.

Any log record at ERROR or above (server errors, mismatched payments, refused AI calls, failed
emails to the team) is emailed to ALERT_EMAILS. Safety rules:
- At most ALERTS_PER_HOUR emails for the same logger and message per hour (shared Redis cache),
  so an error loop can't flood the inbox or the email provider.
- The email holds only the logger, the message, the request's method and path (never the query
  string, form data, cookies or headers) and the exception's traceback.
- Sending is fail-silent and never logs, so a broken email provider can't cause an alert loop.
"""
import hashlib
import logging
import traceback

from django.conf import settings

from .observability import scrub

SUBJECT_MAX = 120


class ThrottledAlertHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            if not settings.ADMINS or not self._allowed(record):
                return
            from django.core.mail import mail_admins
            mail_admins(self._subject(record), self._body(record), fail_silently=True)
        except Exception:  # noqa: BLE001, S110 (an alert must never break the request that raised it)
            pass

    @staticmethod
    def _allowed(record: logging.LogRecord) -> bool:
        from django.core.cache import cache
        key_source = f"{record.name}|{getattr(record, 'log_template', record.msg)}".encode("utf-8", "replace")
        key = "alert:" + hashlib.sha256(key_source).hexdigest()[:32]
        cache.add(key, 0, timeout=3600)      # starts the one-hour window for this problem
        try:
            count = cache.incr(key)
        except ValueError:          # expired between add and incr
            cache.set(key, 1, timeout=3600)
            count = 1
        return count <= settings.ALERTS_PER_HOUR

    @staticmethod
    def _subject(record: logging.LogRecord) -> str:
        message = " ".join(str(record.getMessage()).split())
        return f"{record.levelname}: {message}"[:SUBJECT_MAX]

    @staticmethod
    def _body(record: logging.LogRecord) -> str:
        lines = [f"Logger: {record.name}", f"Level: {record.levelname}", f"Message: {record.getMessage()}"]
        request = getattr(record, "request", None)
        if request is not None:
            lines.append(f"Request: {getattr(request, 'method', '?')} {getattr(request, 'path', '?')}")
        if record.exc_info:
            lines += ["", scrub("".join(traceback.format_exception(*record.exc_info)))]
        lines += ["", f"At most {settings.ALERTS_PER_HOUR} emails an hour are sent for the same problem."]
        return "\n".join(lines)
