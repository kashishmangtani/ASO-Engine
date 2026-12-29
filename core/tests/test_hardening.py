"""Go-live hardening: AI spending caps, error alerts, health check, retention, deploy check, strict CSP."""
import logging
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.conf import settings
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import Organisation
from core import ai_budget
from core.checks import database_role_obeys_row_level_security
from core.models import AiSpend, AuditLog, Lead, Order, WebhookEvent
from topnotch.alerts import ThrottledAlertHandler

HAIKU = "claude-haiku-5-5"


@override_settings(AI_KILL_SWITCH=False, AI_DAILY_BUDGET_USD=1.0, AI_DAILY_BUDGET_PER_ORG_USD=0.10)
class AiBudgetTests(TestCase):
    def call(self, organisation=None, max_output_tokens=1000, prompt_chars=3000, usage=(1000, 500)):
        with ai_budget.ai_call("test", HAIKU, organisation=organisation, max_output_tokens=max_output_tokens,
                               prompt_chars=prompt_chars) as recorder:
            if usage:
                recorder.record(*usage)

    def test_a_call_is_recorded_at_its_real_cost(self):
        self.call(usage=(10_000, 2_000))
        spend = AiSpend.objects.get()
        self.assertTrue(spend.settled)
        self.assertEqual((spend.input_tokens, spend.output_tokens), (10_000, 2_000))
        self.assertEqual(spend.cost_microusd, 10_000 * 0.10 + 2_000 * 0.50)   # $0.002

    def test_a_call_that_failed_before_a_response_costs_nothing(self):
        with self.assertRaises(RuntimeError):
            with ai_budget.ai_call("test", HAIKU, max_output_tokens=1000, prompt_chars=10):
                raise RuntimeError("network down")
        self.assertEqual(AiSpend.objects.get().cost_microusd, 0)

    def test_daily_cap_refuses_before_calling(self):
        AiSpend.objects.create(purpose="earlier", model=HAIKU, cost_microusd=999_500, settled=True)
        with self.assertLogs("topnotch.ai_budget", "ERROR"), self.assertRaises(ai_budget.BudgetExceeded) as e:
            self.call()
        self.assertEqual(e.exception.code, "daily_budget")
        self.assertEqual(AiSpend.objects.count(), 1, "nothing reserved for a refused call")

    def test_yesterdays_spend_does_not_count(self):
        old = AiSpend.objects.create(purpose="earlier", model=HAIKU, cost_microusd=999_000, settled=True)
        AiSpend.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=1, hours=1))
        self.call()

    def test_worst_case_is_reserved_so_one_call_cannot_blow_the_cap(self):
        # 16,000 output tokens of Opus 5.5 is $0.32 on its own, more than the $0.10 per-organisation cap.
        org = Organisation.objects.create(name="Clinic")
        with self.settings(AI_MODEL_PRICES={**settings.AI_MODEL_PRICES}), self.assertLogs("topnotch.ai_budget", "ERROR"):
            with self.assertRaises(ai_budget.BudgetExceeded) as e:
                with ai_budget.ai_call("test", "claude-opus-5-5", organisation=org, max_output_tokens=16_000,
                                       prompt_chars=100):
                    self.fail("the call must not run")
        self.assertEqual(e.exception.code, "org_daily_budget")

    def test_per_organisation_cap_leaves_other_organisations_alone(self):
        a, b = Organisation.objects.create(name="A"), Organisation.objects.create(name="B")
        AiSpend.objects.create(purpose="earlier", organisation=a, model=HAIKU, cost_microusd=99_500, settled=True)
        with self.assertLogs("topnotch.ai_budget", "ERROR"), self.assertRaises(ai_budget.BudgetExceeded):
            self.call(organisation=a)
        self.call(organisation=b)

    def test_kill_switch_and_unpriced_models_refuse(self):
        with self.settings(AI_KILL_SWITCH=True), self.assertLogs("topnotch.ai_budget", "ERROR"):
            with self.assertRaises(ai_budget.BudgetExceeded) as e:
                self.call()
        self.assertEqual(e.exception.code, "kill_switch")
        with self.assertLogs("topnotch.ai_budget", "ERROR"), self.assertRaises(ai_budget.BudgetExceeded) as e:
            with ai_budget.ai_call("test", "claude-unknown-1", max_output_tokens=10, prompt_chars=10):
                pass
        self.assertEqual(e.exception.code, "unpriced_model")

    def test_the_report_model_has_a_price(self):
        self.assertIn(settings.AUDIT_REPORT_MODEL, settings.AI_MODEL_PRICES)

    @mock.patch("core.report.run_audit")
    @mock.patch("core.report.llm.structured")
    def test_a_refused_report_shows_the_plain_unavailable_message(self, claude, audit):
        from core.tests.test_payments import AUDIT
        audit.return_value = dict(AUDIT)
        order = Order.objects.create(email="a@example.com", website="example.com", currency="USD", amount=650,
                                     status=Order.Status.PAID)
        with self.settings(AI_KILL_SWITCH=True), self.assertLogs("topnotch.ai_budget", "ERROR"):
            with self.captureOnCommitCallbacks(execute=True):      # the background job runs on commit
                self.client.get(f"/audit/r/{order.token}", secure=True)
            r = self.client.get(f"/audit/r/{order.token}", secure=True)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "unavailable right now")
        claude.assert_not_called()
        order.refresh_from_db()
        self.assertEqual(order.report_error, "ai_unavailable")


@override_settings(ADMINS=[("Alerts", "alerts@example.com")], ALERTS_PER_HOUR=2)
class AlertTests(TestCase):
    def setUp(self):
        cache.clear()
        self.log = logging.getLogger("topnotch.test_alerts")
        self.handler = ThrottledAlertHandler(level=logging.ERROR)
        self.log.addHandler(self.handler)
        self.addCleanup(self.log.removeHandler, self.handler)

    def test_errors_are_emailed_without_form_data_and_throttled(self):
        request = mock.Mock(method="POST", path="/check", POST={"email": "secret@example.com"},
                            META={"HTTP_COOKIE": "sessionid=abc"}, GET={"q": "private"})
        for _ in range(5):
            try:
                raise ValueError("boom")
            except ValueError:
                self.log.exception("Something failed", extra={"request": request})
        self.assertEqual(len(mail.outbox), 2, "at most ALERTS_PER_HOUR emails for the same problem")
        body = mail.outbox[0].body
        self.assertIn("Something failed", mail.outbox[0].subject)
        self.assertIn("POST /check", body)
        self.assertIn("ValueError: boom", body)
        for secret in ("secret@example.com", "sessionid", "private"):
            self.assertNotIn(secret, body)

    def test_warnings_are_not_emailed(self):
        self.log.warning("just a warning")
        self.assertEqual(mail.outbox, [])

    def test_alerts_are_wired_into_logging(self):
        self.assertIn("alerts", settings.LOGGING["root"]["handlers"])
        self.assertTrue(settings.ADMINS)
        # Django's own AdminEmailHandler would email full request reports (form data, cookies), unthrottled.
        from django.utils.log import AdminEmailHandler
        for name in ("django", "django.request", ""):
            self.assertFalse(any(isinstance(h, AdminEmailHandler) for h in logging.getLogger(name).handlers), name)

    def test_a_server_error_sends_one_safe_alert(self):
        from django.test import Client
        client = Client(raise_request_exception=False)
        # (no assertLogs here: it would stop the record from reaching the root logger's alert handler)
        with mock.patch("core.views.render", side_effect=RuntimeError("template exploded")):
            r = client.get("/?email=private@example.com", secure=True)
        self.assertEqual(r.status_code, 500)
        self.assertNotIn(b"template exploded", r.content, "no stack trace to the visitor (rule 10)")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("RuntimeError: template exploded", mail.outbox[0].body)
        self.assertNotIn("private@example.com", mail.outbox[0].body)


class HealthTests(TestCase):
    def test_healthy(self):
        r = self.client.get("/healthz", secure=True)
        self.assertEqual((r.status_code, r.content), (200, b"ok"))

    def test_broken_cache_is_reported_without_details(self):
        with mock.patch("django.core.cache.cache.get", side_effect=ConnectionError("redis down at 10.0.0.5")), \
                self.assertLogs("topnotch.health", "ERROR"):
            r = self.client.get("/healthz", secure=True)
        self.assertEqual((r.status_code, r.content), (503, b"unavailable"))


class RetentionTests(TestCase):
    def age(self, obj, days, field="created_at"):
        type(obj).objects.filter(pk=obj.pk).update(**{field: timezone.now() - timedelta(days=days)})

    def test_old_personal_data_is_deleted_and_records_we_must_keep_stay(self):
        old_lead, new_lead = Lead.objects.create(email="old@example.com"), Lead.objects.create(email="new@example.com")
        self.age(old_lead, 400)
        unpaid = Order.objects.create(email="u@example.com", currency="USD", amount=650)
        paid = Order.objects.create(email="p@example.com", currency="USD", amount=650, status=Order.Status.PAID)
        self.age(unpaid, 120)
        self.age(paid, 2000)
        hook = WebhookEvent.objects.create(event_id="evt_old_000001", event="payment_link.paid", order=unpaid)
        self.age(hook, 500, "received_at")
        recent_log, old_log = AuditLog.objects.create(action="login"), AuditLog.objects.create(action="login")
        self.age(recent_log, 179)
        self.age(old_log, 400)
        expired = SessionStore()
        expired.create()
        Session.objects.filter(session_key=expired.session_key).update(expire_date=timezone.now() - timedelta(days=1))

        out = StringIO()
        call_command("purge_old_data", "--dry-run", stdout=out)
        self.assertIn("Would delete 1 free-check and contact leads", out.getvalue())
        self.assertTrue(Lead.objects.filter(pk=old_lead.pk).exists(), "dry run deletes nothing")

        call_command("purge_old_data", stdout=StringIO())
        self.assertEqual(list(Lead.objects.values_list("email", flat=True)), ["new@example.com"])
        self.assertEqual(list(Order.objects.values_list("email", flat=True)), ["p@example.com"])
        self.assertFalse(WebhookEvent.objects.exists())
        self.assertEqual(list(AuditLog.objects.values_list("pk", flat=True)), [recent_log.pk])
        self.assertFalse(Session.objects.filter(session_key=expired.session_key).exists())

    def test_security_logs_are_kept_at_least_180_days(self):
        self.assertGreaterEqual(settings.RETENTION_DAYS["audit_log"], 180)


class DeployCheckTests(TestCase):
    databases = {"default"}

    def test_the_test_role_passes_the_row_level_security_check(self):
        self.assertEqual(database_role_obeys_row_level_security(databases=["default"]), [])

    def test_a_superuser_role_is_refused(self):
        with mock.patch.object(connection, "cursor") as cursor:
            cursor.return_value.__enter__.return_value.fetchone.return_value = ("postgres", True, False)
            errors = database_role_obeys_row_level_security(databases=["default"])
        self.assertEqual([e.id for e in errors], ["topnotch.E001"])


class StrictCspTests(TestCase):
    def test_no_unsafe_inline_anywhere(self):
        csp = self.client.get("/", secure=True)["Content-Security-Policy"]
        self.assertNotIn("unsafe-inline", csp)
        self.assertIn("style-src 'self' https://fonts.googleapis.com", csp)
