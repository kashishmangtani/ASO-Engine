"""Staff-only pages (rule 14): sign-in plus 2FA (accounts.middleware), staff flag checked here, a 404 for
everyone else so the pages' existence isn't revealed, noindex, and disallowed in robots.txt."""
from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.db.models import Count, Sum
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from accounts.rls import system_access
from accounts.signals import record

from . import ai_breaker, ai_budget
from .models import AiSpend, FunnelEvent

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
