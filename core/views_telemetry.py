"""Browser telemetry (production readiness item 32): JavaScript errors from our own pages.

app/static/app.js sends at most 5 errors per page view, and only errors thrown by our own scripts (not browser
extensions). This endpoint is public (no sign-in, no CSRF token: the pages that report errors may have no
form), so it is strict: POST only, a small JSON body, a fixed set of capped fields, 20 reports a minute per
address, and it only writes a log line (and a Sentry event when Sentry is on). It changes no data and always
answers 204 with an empty body, so nothing the browser sent is reflected back (rule 3).
"""
import json
import logging

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from topnotch.observability import scrub

from .forms import ClientErrorForm
from .ratelimits import limit

log = logging.getLogger("topnotch.client")
MAX_BODY = 4096


def _no_content():
    return HttpResponse(status=204)


@login_not_required     # public on purpose (rule 2): listed in docs/routes.md
@csrf_exempt            # changes no data; see the module docstring
@require_POST
def client_errors(request):
    if limited := limit(request, "client-errors", "20/m"):
        return limited
    if len(request.body) > MAX_BODY or request.content_type != "application/json":
        return HttpResponse(status=400)
    try:
        payload = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return HttpResponse(status=400)
    form = ClientErrorForm(payload if isinstance(payload, dict) else {})
    if not form.is_valid():
        return HttpResponse(status=400)
    data = form.cleaned_data
    message = scrub(" ".join(data["message"].split()))
    log.warning("Browser error on %s: %s (%s:%s:%s)", data["page"], message, data["source"],
                data["line"] or 0, data["column"] or 0)
    if settings.SENTRY_ENABLED:
        import sentry_sdk
        with sentry_sdk.new_scope() as scope:
            scope.fingerprint = ["browser-error", data["source"], message]
            scope.set_tag("origin", "browser")
            scope.set_tag("page", data["page"])
            sentry_sdk.capture_message(f"Browser error: {message} ({data['source']}:{data['line'] or 0})",
                                       level="error")
    return _no_content()
