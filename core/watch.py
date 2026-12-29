"""Health watch (production readiness item 34): every 5 minutes the worker looks for trouble nobody would see
in a single request, and logs an ERROR (which emails ALERT_EMAILS, topnotch/alerts.py) for each problem.

- stuck reports: a paid report waiting or being written for over 30 minutes, or retrying for over 3 hours
- AI failures: at least 5 calls in the last hour and 30% or more of them got no reply
- AI spend: today's spend past 80% of the daily cap, or past twice the average of the previous 7 days

Each alert names its section of docs/runbooks/incidents.md, and the same problem is alerted at most once an
hour (shared cache), so a problem that lasts all day sends one email an hour, not twelve.
"""
import logging
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Q, Sum
from django.utils import timezone

from accounts.rls import system_access

from . import ai_budget
from .models import AiSpend, Order

log = logging.getLogger("topnotch.watch")

RUNBOOK = "https://github.com/kashishmangtani/ASO-Engine/blob/main/docs/runbooks/incidents.md"
STUCK_AFTER = timedelta(minutes=30)
RETRYING_STUCK_AFTER = timedelta(hours=3)
FAILURE_MIN_CALLS = 5
FAILURE_RATE = 0.3
SPEND_CAP_SHARE = 0.8
SPEND_SPIKE = 2.0
SPIKE_MIN_USD = 1.0          # ignore "twice the average" while daily spend is pocket change
ALERT_EVERY = 60 * 60


def _alert(key: str, anchor: str, message: str, *args) -> bool:
    if not cache.add(f"watch:{key}", 1, ALERT_EVERY):
        return False
    log.error(message + " Runbook: %s#%s", *args, RUNBOOK, anchor)
    return True


def stuck_reports(now) -> int:
    S = Order.ReportStatus
    return Order.objects.filter(
        Q(report_status__in=[S.QUEUED, S.RUNNING], report_status_at__lt=now - STUCK_AFTER)
        | Q(report_status=S.RETRYING, report_status_at__lt=now - RETRYING_STUCK_AFTER)
    ).count()


def ai_failures(now) -> tuple[int, int]:
    counts = AiSpend.objects.filter(created_at__gte=now - timedelta(hours=1), succeeded__isnull=False).aggregate(
        calls=Count("id"), failed=Count("id", filter=Q(succeeded=False)))
    return counts["calls"], counts["failed"]


def spend_usd(now) -> tuple[float, float]:
    """(today so far, average of each of the previous 7 full days) in US dollars."""
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today = ai_budget.spent_today_microusd() / 1_000_000
    week = AiSpend.objects.filter(created_at__gte=today_start - timedelta(days=7), created_at__lt=today_start)
    return today, (week.aggregate(t=Sum("cost_microusd"))["t"] or 0) / 1_000_000 / 7


def run(now=None) -> list[str]:
    """Check everything; return the names of the problems found (the alerts themselves are throttled)."""
    now = now or timezone.now()
    found = []
    with system_access("health watch: counts across organisations for alerts"):
        stuck = stuck_reports(now)
        calls, failed = ai_failures(now)
        today, average = spend_usd(now)
    if stuck:
        found.append("stuck_reports")
        _alert("stuck_reports", "stuck-reports", "%s paid report(s) stuck in the queue.", stuck)
    if calls >= FAILURE_MIN_CALLS and failed / calls >= FAILURE_RATE:
        found.append("ai_failures")
        _alert("ai_failures", "ai-failures", "%s of %s AI calls in the last hour got no reply.", failed, calls)
    cap = settings.AI_DAILY_BUDGET_USD
    if cap and today >= cap * SPEND_CAP_SHARE:
        found.append("ai_spend_cap")
        _alert("ai_spend_cap", "ai-spend", "AI spend today is $%.2f, %d%% of the $%.2f daily cap.",
               today, round(100 * today / cap), cap)
    elif today >= SPIKE_MIN_USD and today >= average * SPEND_SPIKE:
        found.append("ai_spend_spike")
        _alert("ai_spend_spike", "ai-spend", "AI spend today is $%.2f, over twice the 7-day average ($%.2f).",
               today, average)
    return found
