import logging
import re

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.http import Http404, HttpResponse, HttpResponseNotAllowed
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.auditor import audit as run_audit
from core.auditor import summarise as summarise_checks

from . import funnel, pricing
from .forms import CheckForm, ContactForm
from .models import Lead
from .ratelimits import limit
from .security import is_human

log = logging.getLogger("topnotch.health")

# Only these messages can be shown: the URL carries a code, never free text (rule 3).
PUBLIC_ERRORS = {
    "invalid": "Please enter a valid website and email.",
    "email": "Please enter a valid email.",
    "captcha": "Please complete the verification and try again.",
}
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{16,64}")
ROBOTS_TXT = "User-agent: *\n" + "".join(
    f"Disallow: {p}\n" for p in ("/app/", "/account/", "/portal/", "/check/", "/audit/pay/", "/audit/r/",
                                  "/audit/callback", "/webhooks/", "/staff/")
)
LEGAL_PAGES = {"terms": "legal/terms.html", "privacy": "legal/privacy.html", "refunds": "legal/refunds.html"}


def pricing_context(request) -> tuple[dict, bool]:
    """Prices for the marketing pages: both currencies, with the one to show first (saved choice, else country)."""
    currency, chosen_now = pricing.resolve_currency(request)
    return {
        # The audit order page (audit/order.html and _currency_switch.html) uses these four.
        "currency": currency,
        "currencies": pricing.CURRENCIES,
        "symbols": pricing.SYMBOLS,
        "audit": pricing.audit_price(currency),
        "cur": currency.lower(),
        "site": pricing.site_prices(),
        "gst_on": settings.GST_ENABLED,
        "gst_rate": settings.GST_RATE_PERCENT,
    }, chosen_now


def render_with_currency(request, template: str, context: dict):
    prices, chosen_now = pricing_context(request)
    response = render(request, template, {**prices, **context})
    if chosen_now:
        pricing.remember_currency(response, prices["currency"])
    return response


@login_not_required     # public on purpose (rule 2): listed in docs/routes.md
@require_GET
def landing(request):
    return render_with_currency(request, "site/home.html", {
        "error": PUBLIC_ERRORS.get(request.GET.get("error", ""), ""),
        "needs_turnstile": True,
    })


# The marketing pages: static content plus live prices. Public on purpose (rule 2): listed in docs/routes.md.
MARKETING_PAGES = {"how-it-works": "site/how_it_works.html", "services": "site/services.html",
                   "pricing": "site/pricing.html", "faq": "site/faq.html"}


@login_not_required     # public on purpose (rule 2): listed in docs/routes.md
@require_GET
def marketing_page(request, page: str):
    # `page` comes from the URL pattern, which only routes the four known names.
    return render_with_currency(request, MARKETING_PAGES[page], {})


@login_not_required     # public on purpose (rule 2): listed in docs/routes.md
@require_POST
def free_check(request):
    form = CheckForm(request.POST)
    if not form.is_valid():
        return redirect("/?error=invalid#check")
    if limited := limit(request, "check", "5/h", message="You've run several free checks in a short time."):
        return limited
    if not is_human(request, form):
        return redirect("/?error=captcha#check")
    website = form.cleaned_data["website"]
    funnel.record("check_started")
    data = run_audit(website, public=True)  # SSRF-guarded fetch (public=True)
    data.pop("page_text", None)
    lead = Lead.objects.create(
        name=form.cleaned_data["name"].strip(), email=form.cleaned_data["email"],
        website=(data.get("url") or website)[:300], source="free-check",
        score=data.get("score"), audit_data=data,
    )
    funnel.record("check_completed")
    return redirect("check_result", token=lead.token)


@login_not_required     # public on purpose (rule 2): listed in docs/routes.md
@require_GET
def check_result(request, token: str):
    if not TOKEN_RE.fullmatch(token):
        raise Http404
    lead = Lead.objects.filter(token=token, source="free-check").first()
    if lead is None:
        raise Http404
    d = lead.audit_data or {}
    checks = d.get("checks", [])
    failed = sorted((c for c in checks if not c["passed"]), key=lambda c: -c["weight"])
    return render(request, "check_result.html", {
        "lead": lead, "d": d, "failed": failed, "passed": len(checks) - len(failed),
        "categories": summarise_checks(checks), "lead_booking_url": "",
    })


@login_not_required     # public on purpose (rule 2): listed in docs/routes.md
@require_http_methods(["GET", "POST"])
def contact(request):
    if request.method == "GET":
        wanted = request.GET.get("plan", "")
        return render_with_currency(request, "site/contact.html", {
            "sent": request.GET.get("sent") == "1",
            "error": PUBLIC_ERRORS.get(request.GET.get("error", ""), ""),
            "chosen_plan": wanted if wanted in pricing.PLAN_NAMES else "",     # whitelist (rule 3)
            "needs_turnstile": True,
        })
    form = ContactForm(request.POST)
    if not form.is_valid():
        return redirect("/contact?error=email")
    if limited := limit(request, "contact", "10/h", message="You've sent several messages in a short time."):
        return limited
    if not is_human(request, form):
        return redirect("/contact?error=captcha")
    plan = form.cleaned_data["plan"] if form.cleaned_data["plan"] in pricing.PLAN_NAMES else ""
    Lead.objects.create(
        name=form.cleaned_data["name"].strip(), email=form.cleaned_data["email"],
        website=form.cleaned_data["website"].strip(), message=form.cleaned_data["message"].strip(),
        source=f"contact – {plan}" if plan else "contact",
    )
    return redirect("/contact?sent=1")


@login_not_required     # public on purpose (rule 2): listed in docs/routes.md
@require_GET
def legal_page(request, page: str):
    # `page` comes from the URL pattern, which only routes the three known names.
    # Retention periods come from settings, so the policy always states what the nightly purge does.
    return render(request, LEGAL_PAGES[page], {"updated": "28 December 2026", "retention": settings.RETENTION_DAYS})


@login_not_required     # public on purpose (rule 2): listed in docs/routes.md
@require_GET
def robots_txt(request):
    body = "User-agent: *\nDisallow: /\n" if settings.IS_STAGING else ROBOTS_TXT
    return HttpResponse(body, content_type="text/plain")


@login_not_required     # public on purpose (rule 2): listed in docs/routes.md
def healthz(request):
    """For the container health check and the external uptime monitor: is the database and cache working?

    The answer is only "ok" or "unavailable"; the reason goes to the log (and an alert email).
    """
    if request.method != "GET":
        return HttpResponseNotAllowed(["GET"])
    from django.core.cache import cache
    from django.db import connection
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        cache.set("healthz", "1", timeout=30)
        if cache.get("healthz") != "1":
            raise RuntimeError("cache did not return the value just written")
    except Exception as e:  # noqa: BLE001 (any failure means "not healthy")
        log.error("Health check failed: %s", type(e).__name__)
        return HttpResponse("unavailable", status=503, content_type="text/plain")
    return HttpResponse("ok", content_type="text/plain")


@login_not_required     # public on purpose (rule 2): listed in docs/routes.md
@require_GET
def readyz(request):
    """For the uptime monitor: database, cache, migrations, background worker and AI models (core/health.py).

    Answers only "ok" or "unavailable"; which part failed goes to the log (and an alert email). Rate limited.
    """
    limited = limit(request, "readyz", "60/m", method="GET")
    if limited:
        return limited
    from . import health
    found = health.problems()
    if found:
        log.error("Readiness check failed: %s", ", ".join(found))
        return HttpResponse("unavailable", status=503, content_type="text/plain")
    return HttpResponse("ok", content_type="text/plain")


@login_not_required     # public on purpose (rule 2): listed in docs/routes.md
def not_found(request, exception=None):
    return HttpResponse("Not found", status=404, content_type="text/plain")


@login_not_required     # public on purpose (rule 2): listed in docs/routes.md
def server_error(request):
    # Never show stack traces to users (rule 10).
    return HttpResponse("Something went wrong. Please try again.", status=500, content_type="text/plain")
