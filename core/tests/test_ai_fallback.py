"""Fallback model and circuit breaker for the paid report (production readiness item 14)."""
from unittest import mock

import anthropic
import httpx2 as httpx
from django.core.cache import cache
from django.test import TestCase

from core import ai_breaker, report
from core.models import AiSpend, Order
from core.tests.test_payments import AUDIT, PLAN

PRIMARY, FALLBACK = "claude-haiku-5-5", "claude-sonnet-5-5"


def api_error(cls):
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    if issubclass(cls, anthropic.APIConnectionError):
        return cls(request=request)
    return cls("down", response=httpx.Response(529 if cls is anthropic.OverloadedError else 500, request=request),
               body=None)


class FallbackTests(TestCase):
    def setUp(self):
        cache.clear()
        self.audit = {**AUDIT, "checks": [dict(c) for c in AUDIT["checks"]]}

    def plan(self, side_effect):
        with mock.patch("core.report.llm.structured", side_effect=side_effect) as claude:
            try:
                return report.write_plan(self.audit), claude
            except report.ReportError as e:
                return e.code, claude

    def models(self, claude):
        return [call.kwargs["model"] for call in claude.call_args_list]

    def test_primary_model_is_used_when_healthy(self):
        (plan, model), claude = self.plan([PLAN])
        self.assertEqual((plan, model), (PLAN, PRIMARY))
        self.assertEqual(self.models(claude), [PRIMARY])

    def test_outage_on_primary_falls_back_once(self):
        for error in (anthropic.OverloadedError, anthropic.InternalServerError, anthropic.APIConnectionError,
                      anthropic.APITimeoutError):
            cache.clear()
            (plan, model), claude = self.plan([api_error(error), PLAN])
            self.assertEqual(model, FALLBACK, error.__name__)
            self.assertEqual(self.models(claude), [PRIMARY, FALLBACK])

    def test_both_down_is_a_temporary_error_for_the_retry_queue(self):
        code, claude = self.plan([api_error(anthropic.OverloadedError)] * 2)
        self.assertEqual(code, "ai_unavailable")
        self.assertIn(code, report_transient())
        self.assertEqual(len(claude.call_args_list), 2)

    def test_our_own_mistakes_do_not_fall_back(self):
        request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        bad = anthropic.BadRequestError("bad", response=httpx.Response(400, request=request), body=None)
        code, claude = self.plan([bad, PLAN])
        self.assertEqual((code, self.models(claude)), ("ai_unavailable", [PRIMARY]))

    def test_breaker_opens_after_five_failures_and_skips_the_model(self):
        for _ in range(ai_breaker.FAILURES):
            self.plan([api_error(anthropic.OverloadedError), PLAN])
        self.assertTrue(ai_breaker.is_open(PRIMARY))
        (plan, model), claude = self.plan([PLAN])
        self.assertEqual(self.models(claude), [FALLBACK], "primary skipped while its breaker is open")

    def test_both_breakers_open_means_no_call_and_no_spend(self):
        cache.set(ai_breaker._open_key(PRIMARY), 1, 60)
        cache.set(ai_breaker._open_key(FALLBACK), 1, 60)
        code, claude = self.plan([PLAN])
        self.assertEqual(code, "ai_busy")
        claude.assert_not_called()
        self.assertFalse(AiSpend.objects.exists())

    def test_a_success_resets_the_failure_count(self):
        for _ in range(ai_breaker.FAILURES - 1):
            ai_breaker.record_failure(PRIMARY)
        ai_breaker.record_success(PRIMARY)
        ai_breaker.record_failure(PRIMARY)
        self.assertFalse(ai_breaker.is_open(PRIMARY))

    def test_breaker_opening_alerts_once(self):
        with self.assertLogs("topnotch.ai_breaker", level="ERROR") as logs:
            for _ in range(ai_breaker.FAILURES + 3):
                ai_breaker.record_failure(PRIMARY)
        self.assertEqual(len(logs.records), 1)

    def test_no_fallback_configured(self):
        with self.settings(AUDIT_REPORT_FALLBACK_MODEL=""):
            code, claude = self.plan([api_error(anthropic.OverloadedError)])
        self.assertEqual((code, self.models(claude)), ("ai_unavailable", [PRIMARY]))

    def test_the_order_records_the_model_that_wrote_it_and_each_call_costs_against_it(self):
        order = Order.objects.create(email="a@example.com", website="example.com", currency="USD", amount=2900,
                                     status=Order.Status.PAID)
        with mock.patch("core.report.run_audit", return_value=dict(self.audit)), \
             mock.patch("core.report.llm.structured", side_effect=[api_error(anthropic.OverloadedError), PLAN]):
            report.generate(order)
        order.refresh_from_db()
        self.assertEqual(order.report_model, FALLBACK)
        self.assertEqual(sorted(AiSpend.objects.filter(order=order).values_list("model", flat=True)),
                         [PRIMARY, FALLBACK])

    def test_fallback_model_is_priced(self):
        from django.conf import settings
        self.assertIn(settings.AUDIT_REPORT_FALLBACK_MODEL, settings.AI_MODEL_PRICES)


def report_transient():
    from core import tasks
    return tasks.TRANSIENT
