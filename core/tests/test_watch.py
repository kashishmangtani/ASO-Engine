"""Health watch (item 34): stuck reports, AI failure rate and AI spend raise throttled alerts with runbook links."""
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from core import tasks, watch
from core.models import AiSpend, Order

S = Order.ReportStatus


def order(status, minutes_ago):
    return Order.objects.create(email="a@example.com", website="example.com", currency="USD", amount=7999,
                                status=Order.Status.PAID, report_status=status,
                                report_status_at=timezone.now() - timedelta(minutes=minutes_ago))


def calls(n, succeeded, usd=0.0, days_ago=0):
    for _ in range(n):
        row = AiSpend.objects.create(purpose="paid_audit_report", model="claude-haiku-5-5", settled=True,
                                     cost_microusd=round(usd * 1_000_000), succeeded=succeeded, latency_ms=900)
        if days_ago:
            AiSpend.objects.filter(pk=row.pk).update(created_at=timezone.now() - timedelta(days=days_ago))


class WatchTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_quiet_when_all_is_well(self):
        order(S.RUNNING, 5)
        order(S.RETRYING, 60)
        calls(10, True)
        self.assertEqual(watch.run(), [])

    def test_stuck_report_alerts_with_runbook_link_once_an_hour(self):
        order(S.QUEUED, 45)
        with self.assertLogs("topnotch.watch", "ERROR") as logs:
            self.assertEqual(watch.run(), ["stuck_reports"])
        self.assertIn("1 paid report(s) stuck", logs.output[0])
        self.assertIn("incidents.md#stuck-reports", logs.output[0])
        with self.assertNoLogs("topnotch.watch", "ERROR"):
            self.assertEqual(watch.run(), ["stuck_reports"])      # still found, but not emailed again

    def test_long_retrying_report_is_stuck(self):
        order(S.RETRYING, 4 * 60)
        with self.assertLogs("topnotch.watch", "ERROR"):
            self.assertEqual(watch.run(), ["stuck_reports"])

    def test_ai_failure_rate(self):
        calls(3, True)
        calls(2, False)
        with self.assertLogs("topnotch.watch", "ERROR") as logs:
            self.assertEqual(watch.run(), ["ai_failures"])
        self.assertIn("2 of 5 AI calls", logs.output[0])

    def test_few_failures_are_not_an_alert(self):
        calls(3, False)
        self.assertEqual(watch.run(), [])

    @override_settings(AI_DAILY_BUDGET_USD=10)
    def test_spend_near_the_daily_cap(self):
        calls(1, True, usd=8.5)
        with self.assertLogs("topnotch.watch", "ERROR") as logs:
            self.assertEqual(watch.run(), ["ai_spend_cap"])
        self.assertIn("85% of the $10.00 daily cap", logs.output[0])

    @override_settings(AI_DAILY_BUDGET_USD=100)
    def test_spend_spike_against_the_last_week(self):
        for day in range(1, 8):
            calls(1, True, usd=1.0, days_ago=day)
        calls(1, True, usd=1.5)
        self.assertEqual(watch.run(), [])                          # 1.5x the average: fine
        calls(1, True, usd=1.0)
        with self.assertLogs("topnotch.watch", "ERROR"):
            self.assertEqual(watch.run(), ["ai_spend_spike"])

    def test_scheduled_every_five_minutes(self):
        job = settings.CELERY_BEAT_SCHEDULE["health-watch"]
        self.assertEqual(job, {"task": "core.tasks.health_watch", "schedule": 300.0})
        self.assertIn(job["task"], tasks.health_watch.app.tasks)
