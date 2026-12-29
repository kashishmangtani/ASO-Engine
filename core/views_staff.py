"""Staff-only pages (rule 14): sign-in plus 2FA (accounts.middleware), staff flag checked here, a 404 for
everyone else so the pages' existence isn't revealed, noindex, and disallowed in robots.txt."""
import re
from datetime import timedelta
from functools import wraps

from allauth.mfa.models import Authenticator
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Count, Exists, Max, OuterRef, Q, Sum
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from accounts.models import Membership, Organisation
from accounts.rls import system_access
from accounts.signals import record
from billing.models import Subscription

from . import ai_breaker, ai_budget, pricing
from .models import AiSpend, AuditLog, DiscoveryCall, FunnelEvent, Lead, Order

RECENT_CALLS = 50


def staff_only(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_staff:
            raise Http404
        response = view(request, *args, **kwargs)
        response["X-Robots-Tag"] = "noindex, nofollow"
        response["Cache-Control"] = "no-store"
        return response
    return wrapper


def _dollars(microusd) -> float:
    return (microusd or 0) / 1_000_000


@require_GET
@staff_only
def ai_spend(request):
    record("staff_viewed_ai_spend", request, request.user)
    month = ai_budget.start_of_month()
    with system_access("staff ai spend page: totals across organisations, staff with 2FA only"):
        this_month = AiSpend.objects.filter(created_at__gte=month)
        context = {
            "today": _dollars(ai_budget.spent_today_microusd()),
            "month": _dollars(this_month.aggregate(t=Sum("cost_microusd"))["t"]),
            "daily_cap": settings.AI_DAILY_BUDGET_USD,
            "org_daily_cap": settings.AI_DAILY_BUDGET_PER_ORG_USD,
            "plan_caps": settings.AI_MONTHLY_BUDGET_BY_PLAN_USD,
            "kill_switch": settings.AI_KILL_SWITCH,
            "by_purpose": _grouped(this_month, "purpose"),
            "by_model": _grouped(this_month, "model"),
            "by_org": _grouped(this_month.exclude(organisation=None), "organisation__name", limit=20),
            "recent": list(AiSpend.objects.select_related("organisation", "order")[:RECENT_CALLS]),
        }
    models = {settings.AUDIT_REPORT_MODEL, settings.AUDIT_REPORT_FALLBACK_MODEL} - {""}
    context["breakers"] = sorted((model, ai_breaker.is_open(model)) for model in models)
    context["dollars"] = _dollars
    return render(request, "staff/ai_spend.html", context)


def _grouped(rows, field: str, limit: int = 10) -> list[dict]:
    return [{"name": row[field], "calls": row["calls"], "usd": _dollars(row["usd"])}
            for row in rows.values(field).annotate(calls=Count("id"), usd=Sum("cost_microusd")).order_by("-usd")[:limit]]


FUNNEL_WINDOWS = (7, 30, 90)
# Each step's rate is out of the step before it on its path. A discovery call is a side path from the free check.
N = FunnelEvent.Name
FUNNEL_PREVIOUS = {N.CHECK_COMPLETED: N.CHECK_STARTED, N.CALL_BOOKED: N.CHECK_COMPLETED, N.CALL_HELD: N.CALL_BOOKED,
                   N.SIGNUP: N.CHECK_COMPLETED, N.CHECKOUT_STARTED: N.SIGNUP, N.PAID: N.CHECKOUT_STARTED,
                   N.REPORT_DELIVERED: N.PAID}


@require_GET
@staff_only
def funnel(request):
    """The sales funnel (item 36): how many reached each step in the last 7, 30 and 90 days. Anonymous counts."""
    record("staff_viewed_funnel", request, request.user)
    now = timezone.now()
    steps = list(FunnelEvent.Name.choices)
    columns = []
    for days in FUNNEL_WINDOWS:
        counts = dict(FunnelEvent.objects.filter(created_at__gte=now - timedelta(days=days))
                      .values_list("name").annotate(n=Count("id")).values_list("name", "n"))
        columns.append({"days": days, "counts": counts})
    rows = []
    for name, label in steps:
        cells = []
        for column in columns:
            n = column["counts"].get(name, 0)
            before = column["counts"].get(FUNNEL_PREVIOUS.get(name), 0)
            cells.append({"n": n, "rate": round(100 * n / before) if before else None})
        rows.append({"label": label, "cells": cells})
    paid = (FunnelEvent.objects.filter(name=FunnelEvent.Name.PAID, created_at__gte=now - timedelta(days=30))
            .values("product", "currency").annotate(n=Count("id")).order_by("-n"))
    return render(request, "staff/funnel.html", {"windows": FUNNEL_WINDOWS, "rows": rows, "paid": list(paid)})


# ------------------------------------------------------------------ the admin pages added in December 2026
# All read-only. Lists are capped; search and filters are validated (rule 3) and only ever used in ORM filters.
LIST_LIMIT = 200
SEARCH_RE = re.compile(r"^[\w@.\- ]{0,100}$")
MONTHS = {"monthly": 1, "half_yearly": 6, "yearly": 12}
SECURITY_WATCH = ("login_failed", "login_code_rejected", "password_reset_code_rejected", "2fa_failed", "2fa_removed")


def _search(request) -> str:
    q = request.GET.get("q", "").strip()
    return q if SEARCH_RE.fullmatch(q) else ""


def _money_by_currency(rows) -> list[str]:
    """[(currency, minor units)] -> ["$12.99", "₹4,999"], one line per currency."""
    totals: dict[str, int] = {}
    for currency, minor in rows:
        totals[currency] = totals.get(currency, 0) + (minor or 0)
    return [pricing.format_money(v, c) for c, v in sorted(totals.items()) if c in pricing.SYMBOLS]


@require_GET
@staff_only
def overview(request):
    """The admin home: the numbers that matter today, with links to each list."""
    record("staff_viewed_overview", request, request.user)
    now = timezone.now()
    User = get_user_model()
    with system_access("staff admin pages: read-only lists across organisations, staff with 2FA only"):
        customers = User.objects.filter(is_staff=False)
        live = list(Subscription.objects.filter(status__in=Subscription.LIVE).values("plan_key", "period", "currency", "amount"))
        paid_30 = Order.objects.filter(status=Order.Status.PAID, paid_at__gte=now - timedelta(days=30))
        context = {
            "companies": Organisation.objects.count(),
            "companies_new": Organisation.objects.filter(created_at__gte=now - timedelta(days=30)).count(),
            "users": customers.count(),
            "active_7": customers.filter(last_login__gte=now - timedelta(days=7)).count(),
            "active_30": customers.filter(last_login__gte=now - timedelta(days=30)).count(),
            "subscriptions": len(live),
            "monthly_revenue": _money_by_currency((r["currency"], r["amount"] // MONTHS.get(r["period"], 1)) for r in live),
            "orders_30": paid_30.count(),
            "orders_revenue_30": _money_by_currency(paid_30.values_list("currency", "amount")),
            "leads_7": Lead.objects.filter(created_at__gte=now - timedelta(days=7)).values("source")
                       .annotate(n=Count("id")).order_by("-n"),
            "calls_next_7": DiscoveryCall.objects.filter(start_at__gte=now, start_at__lt=now + timedelta(days=7))
                            .exclude(status=DiscoveryCall.Status.CANCELLED).count(),
            "checks_30": FunnelEvent.objects.filter(name=FunnelEvent.Name.CHECK_COMPLETED,
                                                    created_at__gte=now - timedelta(days=30)).count(),
            "security_24h": AuditLog.objects.filter(action__in=SECURITY_WATCH, created_at__gte=now - timedelta(hours=24)).count(),
            "recent_security": list(AuditLog.objects.filter(action__in=SECURITY_WATCH).select_related("actor")[:6]),
        }
    context.update(ai_today=_dollars(ai_budget.spent_today_microusd()), ai_cap=settings.AI_DAILY_BUDGET_USD,
                   payments_on=settings.PAYMENTS_ENABLED, kill_switch=settings.AI_KILL_SWITCH,
                   analytics_on=bool(settings.CLOUDFLARE_WEB_ANALYTICS_TOKEN))
    return render(request, "staff/overview.html", context)


@require_GET
@staff_only
def customers(request):
    """Companies and the people who sign in to them. "Active" = signed in within the period (User.last_login)."""
    record("staff_viewed_customers", request, request.user)
    q = _search(request)
    now = timezone.now()
    User = get_user_model()
    with system_access("staff admin pages: read-only lists across organisations, staff with 2FA only"):
        orgs = Organisation.objects.annotate(
            people=Count("memberships", distinct=True),
            last_sign_in=Max("memberships__user__last_login"),
        ).select_related("service_profile").order_by("-created_at")
        people = User.objects.filter(is_staff=False).annotate(
            has_2fa=Exists(Authenticator.objects.filter(user=OuterRef("pk"))),
        ).prefetch_related("memberships__organisation").order_by("-last_login", "-date_joined")
        if q:
            orgs = orgs.filter(Q(name__icontains=q) | Q(memberships__user__email__icontains=q)).distinct()
            people = people.filter(Q(email__icontains=q) | Q(name__icontains=q) | Q(memberships__organisation__name__icontains=q)).distinct()
        orgs = list(orgs[:LIST_LIMIT])
        plans = {}
        for sub in Subscription.objects.filter(organisation__in=orgs).order_by("created_at"):
            plans[sub.organisation_id] = sub          # the newest one wins
        owners = {m.organisation_id: m.user.email for m in
                  Membership.objects.filter(organisation__in=orgs, role=Membership.Role.OWNER).select_related("user")}
        context = {
            "q": q, "orgs": orgs, "plans": plans, "owners": owners, "people": list(people[:LIST_LIMIT]),
            "active": [(days, User.objects.filter(is_staff=False, last_login__gte=now - timedelta(days=days)).count())
                       for days in (1, 7, 30, 90)],
            "live_states": Subscription.LIVE,
        }
    return render(request, "staff/customers.html", context)


@require_GET
@staff_only
def orders(request):
    """One-off orders (audits) and plan subscriptions, newest first."""
    record("staff_viewed_orders", request, request.user)
    status = request.GET.get("status", "")
    status = status if status in Order.Status.values else ""       # whitelist (rule 3)
    with system_access("staff admin pages: read-only lists across organisations, staff with 2FA only"):
        rows = Order.objects.select_related("organisation").order_by("-created_at")
        if status:
            rows = rows.filter(status=status)
        context = {
            "status": status, "statuses": Order.Status.choices,
            "orders": list(rows[:LIST_LIMIT]),
            "subscriptions": list(Subscription.objects.select_related("organisation").order_by("-created_at")[:LIST_LIMIT]),
            "money": pricing.format_money,
        }
    return render(request, "staff/orders.html", context)


LEAD_SOURCES = {"free-check": "Free check", "contact": "Contact form"}


@require_GET
@staff_only
def leads(request):
    """Free-check results and contact-form messages, newest first."""
    record("staff_viewed_leads", request, request.user)
    source = request.GET.get("source", "")
    source = source if source in LEAD_SOURCES else ""              # whitelist (rule 3)
    q = _search(request)
    rows = Lead.objects.order_by("-created_at")
    if source:
        rows = rows.filter(source=source)
    if q:
        rows = rows.filter(Q(email__icontains=q) | Q(name__icontains=q) | Q(website__icontains=q))
    return render(request, "staff/leads.html", {"leads": list(rows[:LIST_LIMIT]), "source": source,
                                                "sources": LEAD_SOURCES, "q": q})


@require_GET
@staff_only
def security(request):
    """The security log (rule 12): sign-ins, failures, password and 2FA changes, and every staff action."""
    record("staff_viewed_security_log", request, request.user)
    now = timezone.now()
    week = AuditLog.objects.filter(created_at__gte=now - timedelta(days=7))
    counts = list(week.values("action").annotate(n=Count("id")).order_by("-n"))
    known = set(AuditLog.objects.values_list("action", flat=True).distinct())
    action = request.GET.get("action", "")
    action = action if action in known else ""                     # only actions that exist (rule 3)
    rows = AuditLog.objects.select_related("actor")
    if action:
        rows = rows.filter(action=action)
    return render(request, "staff/security.html", {
        "entries": list(rows[:LIST_LIMIT]), "counts": counts, "action": action, "watch": SECURITY_WATCH,
    })


def _set(value) -> str:
    return "Set" if value else "Not set"


@require_GET
@staff_only
def site_settings(request):
    """What the server is running with, read-only. Secrets show only whether they are set, never their value."""
    record("staff_viewed_settings", request, request.user)
    s = settings
    groups = [
        ("Site", [
            ("Environment", f"{s.SITE_ENVIRONMENT} (APP_ENV={s.APP_ENV})", "SITE_ENVIRONMENT, APP_ENV"),
            ("Release", s.RELEASE or "not set", "RELEASE"),
            ("Business name", s.AGENCY_NAME, "AGENCY_NAME"),
            ("Business email", s.AGENCY_EMAIL, "AGENCY_EMAIL"),
            ("Allowed host names", ", ".join(s.ALLOWED_HOSTS), "ALLOWED_HOSTS"),
        ]),
        ("Selling", [
            ("Online payment", "On" if s.PAYMENTS_ENABLED else "Off: plan buttons go to the contact form", "PAYMENTS_ENABLED"),
            ("GST on rupee prices", f"On, {s.GST_RATE_PERCENT}%" if s.GST_ENABLED else "Off", "GST_ENABLED, GST_RATE_PERCENT"),
            ("Discovery-call booking link", s.CAL_BOOKING_URL or "not set: /call/ shows the contact form", "CAL_BOOKING_URL"),
        ]),
        ("AI", [
            ("Kill switch", "ON: every AI call is refused" if s.AI_KILL_SWITCH else "Off", "AI_KILL_SWITCH"),
            ("Report model", f"{s.AUDIT_REPORT_MODEL} (fallback {s.AUDIT_REPORT_FALLBACK_MODEL})",
             "AUDIT_REPORT_MODEL, AUDIT_REPORT_FALLBACK_MODEL"),
            ("Daily AI budget", f"${s.AI_DAILY_BUDGET_USD:.2f} in total, ${s.AI_DAILY_BUDGET_PER_ORG_USD:.2f} per company",
             "AI_DAILY_BUDGET_USD, AI_DAILY_BUDGET_PER_ORG_USD"),
            ("Monthly AI budget by plan", " · ".join(f"{k} ${v:.2f}" for k, v in s.AI_MONTHLY_BUDGET_BY_PLAN_USD.items()),
             "AI_MONTHLY_BUDGET_*_USD"),
        ]),
        ("Monitoring", [
            ("Alert emails", f"{len(s.ADMINS)} address(es)", "ALERT_EMAILS"),
            ("Website analytics (Cloudflare)", "On" if s.CLOUDFLARE_WEB_ANALYTICS_TOKEN else "Off", "CLOUDFLARE_WEB_ANALYTICS_TOKEN"),
            ("Error tracking (Sentry)", "On" if s.SENTRY_ENABLED else "Off", "SENTRY_DSN"),
            ("Outgoing email server", s.EMAIL_HOST or "not set (emails are printed to the log)", "EMAIL_HOST"),
        ]),
        ("Keeping data", [(k.replace("_", " ").capitalize().replace("Ai ", "AI "), f"{v} days", f"RETENTION_{k.upper()}_DAYS")
                          for k, v in s.RETENTION_DAYS.items()]),
        ("Secrets (value never shown)", [
            ("CAPTCHA (Turnstile)", _set(s.TURNSTILE_SITE_KEY and s.TURNSTILE_SECRET_KEY), "TURNSTILE_*"),
            ("Razorpay keys", _set(s.RAZORPAY_KEY_ID and s.RAZORPAY_KEY_SECRET), "RAZORPAY_KEY_*"),
            ("Razorpay webhook secret", _set(s.RAZORPAY_WEBHOOK_SECRET), "RAZORPAY_WEBHOOK_SECRET"),
            ("Anthropic API key", _set(s.ANTHROPIC_API_KEY), "ANTHROPIC_API_KEY"),
            ("Cal.com webhook secret", _set(s.CAL_WEBHOOK_SECRET), "CAL_WEBHOOK_SECRET"),
        ]),
    ]
    return render(request, "staff/settings.html", {"groups": groups})
