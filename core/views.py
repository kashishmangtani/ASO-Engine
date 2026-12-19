import re

from django.conf import settings
from django.http import Http404, HttpResponse, HttpResponseNotAllowed
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from django_ratelimit.core import is_ratelimited

from app.auditor import audit as run_audit
from app.auditor import summarise as summarise_checks

from . import pricing
from .forms import CheckForm, ContactForm
from .models import Lead
from .security import is_human

# Only these messages can be shown: the URL carries a code, never free text (rule 3).
PUBLIC_ERRORS = {
    "invalid": "Please enter a valid website and email.",
    "email": "Please enter a valid email.",
    "rate": "Too many requests. Please try again later.",
    "captcha": "Please complete the verification and try again.",
}
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{16,64}")
ROBOTS_TXT = "User-agent: *\n" + "".join(
    f"Disallow: {p}\n" for p in ("/app/", "/account/", "/portal/", "/check/", "/audit/pay/", "/audit/r/",
                                  "/audit/callback", "/webhooks/")
)
LEGAL_PAGES = {"terms": "legal/terms.html", "privacy": "legal/privacy.html", "refunds": "legal/refunds.html"}


def _limited(request, group: str, rate: str) -> bool:
    return is_ratelimited(request, group=group, key="ip", rate=rate, method="POST", increment=True)


def pricing_context(request) -> tuple[dict, bool]:
    currency, chosen_now = pricing.resolve_currency(request)
    return {
        "currency": currency,
        "currencies": pricing.CURRENCIES,
        "symbols": pricing.SYMBOLS,
        "periods": pricing.PERIODS,
        "plans": pricing.plan_cards(currency),
        "audit": pricing.audit_price(currency),
        "packages": pricing.PACKAGES,
        "package_currency": pricing.PACKAGE_CURRENCY,
    }, chosen_now


def render_with_currency(request, template: str, context: dict):
    prices, chosen_now = pricing_context(request)
    response = render(request, template, {**prices, **context})
    if chosen_now:
        pricing.remember_currency(response, prices["currency"])
    return response


@require_GET
def landing(request):
    where = "contact" if request.GET.get("where") == "contact" else "check"
    return render_with_currency(request, "landing.html", {
        "sent": request.GET.get("sent") == "1",
        "error": PUBLIC_ERRORS.get(request.GET.get("error", ""), ""),
        "where": where,
        "booking_url": "",  # Cal.com booking moves over in the booking PR
    })


@require_POST
def free_check(request):
    form = CheckForm(request.POST)
    if not form.is_valid():
        return redirect("/?error=invalid#check")
    if _limited(request, "check", "5/h"):
        return redirect("/?error=rate#check")
    if not is_human(request, form):
        return redirect("/?error=captcha#check")
    website = form.cleaned_data["website"]
    data = run_audit(website, public=True)  # SSRF-guarded fetch (public=True)
    data.pop("page_text", None)
    lead = Lead.objects.create(
        name=form.cleaned_data["name"].strip(), email=form.cleaned_data["email"],
        website=(data.get("url") or website)[:300], source="free-check",
        score=data.get("score"), audit_data=data,
    )
    return redirect("check_result", token=lead.token)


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


@require_http_methods(["GET", "POST"])
def contact(request):
    if request.method == "GET":
        return render(request, "legal/contact.html", {
            "sent": request.GET.get("sent") == "1",
            "error": PUBLIC_ERRORS.get(request.GET.get("error", ""), ""),
            "needs_turnstile": True,
        })
    # Where to send the visitor back: whitelisted, never taken from the request as a URL (rule 3).
    back = "/contact?" if request.POST.get("back") == "contact" else "/?where=contact&"
    anchor = "" if back.startswith("/contact") else "#contact"
    form = ContactForm(request.POST)
    if not form.is_valid():
        return redirect(f"{back}error=email{anchor}")
    if _limited(request, "contact", "10/h"):
        return redirect(f"{back}error=rate{anchor}")
    if not is_human(request, form):
        return redirect(f"{back}error=captcha{anchor}")
    plan = form.cleaned_data["plan"] if form.cleaned_data["plan"] in pricing.PLAN_NAMES else ""
    Lead.objects.create(
        name=form.cleaned_data["name"].strip(), email=form.cleaned_data["email"],
        website=form.cleaned_data["website"].strip(), message=form.cleaned_data["message"].strip(),
        source=f"contact – {plan}" if plan else "contact",
    )
    return redirect("/contact?sent=1" if anchor == "" else "/?sent=1#contact")


@require_GET
def legal_page(request, page: str):
    # `page` comes from the URL pattern, which only routes the three known names.
    return render(request, LEGAL_PAGES[page], {"updated": "19 December 2026"})


@require_GET
def robots_txt(request):
    return HttpResponse(ROBOTS_TXT, content_type="text/plain")


def healthz(request):
    if request.method != "GET":
        return HttpResponseNotAllowed(["GET"])
    return HttpResponse("ok", content_type="text/plain")


def not_found(request, exception=None):
    return HttpResponse("Not found", status=404, content_type="text/plain")


def server_error(request):
    # Never show stack traces to users (rule 10).
    return HttpResponse("Something went wrong. Please try again.", status=500, content_type="text/plain")
