"""The paid report is written by a background job, never inside a web request (production readiness, phase 1).

Covers: payment queues the job; the page never calls Claude or holds a lock; one job per order; temporary failures
retry with growing, randomised delays and the page says "delayed, we'll email you"; giving up alerts us and offers
"Try again"; a lost job is queued again; the buyer is emailed the link; Claude calls time out.
"""
from datetime import timedelta
from unittest import mock

from django.core import mail
from django.db import connection
from django.test import SimpleTestCase, TransactionTestCase
from django.utils import timezone

from app import llm
from core import report, tasks
from core.models import Order
from core.tests.test_payments import AUDIT, PLAN, Base

S = Order.ReportStatus


def fake_generate(order):
    order.audit_data, order.report, order.report_generated_at = dict(AUDIT), PLAN, timezone.now()
    order.save(update_fields=["audit_data", "report", "report_generated_at"])


class ReportQueueTests(Base):
    def paid_order(self, **kw):
        return self.make_order(status="paid", **kw)

    @mock.patch("core.tasks.generate_report.delay")
    def test_confirmed_payment_queues_the_report(self, delay):
        order = self.make_order()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.webhook(self.paid_event(order)).status_code, 200)
        delay.assert_called_once_with(order.pk)
        order.refresh_from_db()
        self.assertEqual(order.report_status, S.QUEUED)

    @mock.patch("core.tasks.generate_report.delay")
    @mock.patch("core.report.generate")
    def test_the_page_only_queues_and_never_writes_the_report_itself(self, generate, delay):
        order = self.paid_order()
        with self.captureOnCommitCallbacks(execute=True):
            for _ in range(3):                                  # reloads don't queue it again
                r = self.get(f"/audit/r/{order.token}")
                self.assertContains(r, "Writing your report")
                self.assertContains(r, "email you the link")
        generate.assert_not_called()
        delay.assert_called_once_with(order.pk)

    @mock.patch("core.tasks.generate_report.delay")
    def test_done_for_you_orders_are_not_queued(self, delay):
        order = self.paid_order(product=Order.Product.SEARCH_AUDIT)
        self.assertFalse(tasks.queue_report(order.pk))
        delay.assert_not_called()

    @mock.patch("core.tasks.generate_report.apply_async")
    @mock.patch("core.report.generate", side_effect=report.ReportError("ai_busy"))
    def test_temporary_failure_retries_later_and_the_page_says_delayed(self, _generate, apply_async):
        order = self.paid_order(report_status=S.QUEUED, report_status_at=timezone.now())
        tasks.generate_report(order.pk)
        order.refresh_from_db()
        self.assertEqual((order.report_status, order.report_attempts, order.report_error), (S.RETRYING, 1, "ai_busy"))
        countdown = apply_async.call_args.kwargs["countdown"]
        self.assertTrue(45 <= countdown <= 75, countdown)        # 60 s +/- 25 %
        r = self.get(f"/audit/r/{order.token}")
        self.assertContains(r, "Your analysis is delayed")
        self.assertContains(r, "email you the link as soon as your report is ready")
        self.assertContains(r, 'content="30"')                    # refreshes slowly while delayed

    def test_retry_delays_grow_with_jitter_and_are_capped(self):
        for attempt, base in ((1, 60), (2, 120), (3, 240), (4, 480), (5, 960), (9, 960)):
            for _ in range(20):
                self.assertTrue(base * 0.75 <= tasks.retry_delay(attempt) <= base * 1.25)

    @mock.patch("core.tasks.generate_report.apply_async")
    @mock.patch("core.report.generate", side_effect=report.ReportError("ai_unavailable"))
    def test_giving_up_alerts_us_and_offers_try_again(self, _generate, apply_async):
        order = self.paid_order(report_status=S.RETRYING, report_status_at=timezone.now(),
                                report_attempts=tasks.MAX_ATTEMPTS - 1)
        with self.assertLogs("core.tasks", "ERROR"):
            tasks.generate_report(order.pk)
        apply_async.assert_not_called()
        order.refresh_from_db()
        self.assertEqual(order.report_status, S.FAILED)
        r = self.get(f"/audit/r/{order.token}")
        self.assertContains(r, "unavailable right now")
        self.assertContains(r, 'href="?retry=1"')

    @mock.patch("core.tasks.generate_report.delay")
    def test_try_again_queues_a_fresh_job_and_is_rate_limited(self, delay):
        order = self.paid_order(report_status=S.FAILED, report_error="ai_unavailable", report_attempts=6,
                                report_status_at=timezone.now())
        for i in range(6):
            Order.objects.filter(pk=order.pk).update(report_status=S.FAILED)
            with self.captureOnCommitCallbacks(execute=True):
                r = self.get(f"/audit/r/{order.token}?retry=1")
            self.assertRedirects(r, f"/audit/r/{order.token}", fetch_redirect_response=False)
            self.assertContains(self.get(f"/audit/r/{order.token}"), "Writing your report")
        self.assertEqual(delay.call_count, 6)
        order.refresh_from_db()
        self.assertEqual(order.report_attempts, 0)
        Order.objects.filter(pk=order.pk).update(report_status=S.FAILED)
        self.assertEqual(self.get(f"/audit/r/{order.token}?retry=1").status_code, 429)

    @mock.patch("core.report.generate", side_effect=TypeError("unexpected library error"))
    def test_an_unexpected_crash_fails_visibly_and_alerts_us(self, _generate):
        order = self.paid_order(report_status=S.QUEUED, report_status_at=timezone.now())
        with self.assertLogs("core.tasks", "ERROR"):
            tasks.generate_report(order.pk)
        order.refresh_from_db()
        self.assertEqual((order.report_status, order.report_error), (S.FAILED, "internal"))
        r = self.get(f"/audit/r/{order.token}")
        self.assertContains(r, "went wrong on our side")
        self.assertContains(r, 'href="?retry=1"')
        self.assertNotContains(r, "TypeError")

    @mock.patch("core.tasks.generate_report.delay")
    def test_a_lost_job_is_queued_again(self, delay):
        order = self.paid_order(report_status=S.RUNNING, report_status_at=timezone.now() - timedelta(minutes=31))
        with self.captureOnCommitCallbacks(execute=True):
            self.get(f"/audit/r/{order.token}")
        delay.assert_called_once_with(order.pk)
        fresh = self.paid_order(razorpay_link_id="plink_FreshLink1", report_status=S.RUNNING,
                                report_status_at=timezone.now())
        self.assertFalse(tasks.queue_report(fresh.pk), "a job that is still running is left alone")

    @mock.patch("core.report.generate", side_effect=fake_generate)
    def test_finished_report_is_emailed_to_the_buyer(self, _generate):
        order = self.paid_order(email="buyer@example.com", report_status=S.QUEUED, report_status_at=timezone.now())
        tasks.generate_report(order.pk)
        order.refresh_from_db()
        self.assertEqual(order.report_status, S.DONE)
        self.assertIsNotNone(order.report_emailed_at)
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["buyer@example.com"])
        self.assertIn(f"https://testserver/audit/r/{order.token}", message.body)
        tasks.generate_report(order.pk)                           # a repeat delivery does nothing
        self.assertEqual(len(mail.outbox), 1)

    def test_claude_calls_time_out(self):
        client = llm.client()
        self.assertEqual(client.timeout, 120)
        self.assertEqual(client.max_retries, 2)


class NoTransactionDuringClaudeTests(TransactionTestCase):
    """The old code held a row lock inside a transaction while Claude answered. The job must not."""

    @mock.patch("core.report.generate")
    def test_report_is_written_outside_any_transaction(self, generate):
        seen = {}
        generate.side_effect = lambda order: seen.setdefault("in_transaction", connection.in_atomic_block)
        order = Order.objects.create(email="a@example.com", website="example.com", currency="USD", amount=7999,
                                     status=Order.Status.PAID, report_status=S.QUEUED, report_status_at=timezone.now())
        tasks.generate_report(order.pk)
        self.assertIs(seen["in_transaction"], False)


class ScheduledJobsTests(SimpleTestCase):
    def test_the_nightly_clean_up_is_scheduled_and_runs_the_purge_command(self):
        from celery.schedules import crontab
        from django.conf import settings
        job = settings.CELERY_BEAT_SCHEDULE["nightly-data-clean-up"]
        self.assertEqual(job["task"], "core.tasks.purge_old_data")
        self.assertEqual(job["schedule"], crontab(hour=3, minute=15))
        self.assertIn(job["task"], tasks.purge_old_data.app.tasks)
        with mock.patch("django.core.management.call_command") as command:
            tasks.purge_old_data()
        command.assert_called_once_with("purge_old_data")
