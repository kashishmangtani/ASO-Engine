"""Decides which jobs are due and queues each one once (the unique constraint makes repeats no-ops).

Only organisations with a live subscription and a filled-in setup form get work. Each kind has one
period key per window, so a job missed while the worker was down is not run twice later on.
"""
from __future__ import annotations

import calendar
from datetime import timedelta

from django.utils import timezone

from accounts.models import Organisation
from billing.models import Subscription, live_subscription
from core.pricing import PLAN_CONTENTS

from .models import ServiceJob

K = ServiceJob.Kind


def due(now, plan_key: str) -> list[tuple[str, str]]:
    now = timezone.localtime(now)
    year, week, _ = now.isocalendar()
    per_month = PLAN_CONTENTS[plan_key]["factchecks_per_month"]
    days = calendar.monthrange(now.year, now.month)[1]
    slot = (now.day - 1) * per_month // days + 1          # the month split into equal fact-check windows
    month = f"{now:%Y-%m}"
    return [(K.TRACK, f"{year}-W{week:02d}"), (K.FACTCHECK, f"{month}-f{slot}"), (K.AUDIT_PLAN, month)]


def enqueue_due(now=None) -> list[ServiceJob]:
    now = now or timezone.now()
    local = timezone.localtime(now)
    last_month = local.replace(day=1) - timedelta(days=1)
    created = []
    orgs = (Organisation.objects.filter(subscriptions__status__in=Subscription.LIVE, service_profile__isnull=False)
            .distinct())
    for org in orgs:
        sub = live_subscription(org)
        if sub is None or sub.plan_key not in PLAN_CONTENTS:
            continue
        wanted = due(now, sub.plan_key)
        had_work = (org.service_jobs.filter(status=ServiceJob.Status.DONE, finished_at__year=last_month.year,
                                            finished_at__month=last_month.month)
                    .exclude(kind=K.REPORT).exists())
        if had_work:
            wanted.append((K.REPORT, f"{last_month:%Y-%m}"))
        for kind, key in wanted:
            job, new = ServiceJob.objects.get_or_create(organisation=org, kind=kind, period_key=key)
            if new:
                created.append(job)
    return created
