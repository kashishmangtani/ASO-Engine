"""Service engine: scheduling, plan limits, job runs, the cost ledger and staff commands (rules 6, 8, 12)."""
import io
import os
from datetime import datetime, timedelta, timezone as dt_tz
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from accounts.models import Organisation, ServiceProfile, User
from app import config, engines as engine_mod, usage
from app.engines import EngineAnswer
from billing.models import RazorpayPlan, Subscription
from core import pricing
from core.models import AuditLog
from service import costs, jobs, scheduler
from service.limits import LimitError, add_fact, add_questions
from service.models import AICall, Fact, ServiceJob, TrackedQuestion

KEYS = {"ANTHROPIC_API_KEY": "k", "OPENAI_API_KEY": "k", "PERPLEXITY_API_KEY": "k", "GEMINI_API_KEY": "k"}
ENGINE_FUNCS = ("ask_claude", "ask_openai", "ask_perplexity", "ask_gemini")


def fake_engine(name, text="1. **Back Bay Dental** is a trusted choice.", error=None):
    def ask(prompt):
        if error:
            return EngineAnswer(name, error=error)
        usage.record("openai", "gpt-6.2-sol", 1000, 200, searches=1)
        return EngineAnswer(name, text, ["https://backbaydental.com/about"])
    return ask


def with_engines(**overrides):
    """Patch all four engine functions (fake answers) and their keys."""
    patches = [mock.patch.dict(os.environ, KEYS)]
    for fn in ENGINE_FUNCS:
        patches.append(mock.patch.object(engine_mod, fn, overrides.get(fn, fake_engine(fn))))
    return patches


class Base(TestCase):
    def setUp(self):
        self.org = Organisation.objects.create(name="Back Bay Dental")
        ServiceProfile.objects.create(organisation=self.org, brand_name="Back Bay Dental",
                                      website="backbaydental.com", industry="Dentist",
                                      competitors="Smile Co\nTooth Hub")
        self.staff = User.objects.create_user("staff@example.com", "a-long-test-password-1", is_staff=True)

    def subscribe(self, org=None, plan="starter", status=Subscription.Status.ACTIVE):
        org = org or self.org
        amount = pricing.plan_cycle_price(plan, "monthly", "USD")["total"]
        rp, _ = RazorpayPlan.objects.get_or_create(plan_key=plan, period="monthly", currency="USD", amount=amount,
                                                   defaults={"razorpay_plan_id": f"plan_{plan}{org.pk}"})
        return Subscription.objects.create(organisation=org, plan_key=plan, period="monthly", currency="USD",
                                           amount=amount, razorpay_plan=rp, status=status)

    def start(self, patches):
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def queued(self, kind, key="2026-W51"):
        return ServiceJob.objects.create(organisation=self.org, kind=kind, period_key=key)


class SchedulerTests(Base):
    NOW = datetime(2026, 12, 16, 9, 0, tzinfo=dt_tz.utc)   # Wednesday of ISO week 51

    def test_live_subscription_gets_this_weeks_jobs_once(self):
        self.subscribe()
        first = scheduler.enqueue_due(self.NOW)
        self.assertEqual(sorted((j.kind, j.period_key) for j in first),
                         [("audit_plan", "2026-12"), ("factcheck", "2026-12-f1"), ("track", "2026-W51")])
        self.assertEqual(scheduler.enqueue_due(self.NOW), [])           # idempotent: nothing twice
        self.assertEqual(ServiceJob.objects.count(), 3)

    def test_no_work_without_live_subscription_or_setup(self):
        for status in (Subscription.Status.HALTED, Subscription.Status.CANCELLED, Subscription.Status.CREATED):
            Subscription.objects.all().delete()
            self.subscribe(status=status)
            self.assertEqual(scheduler.enqueue_due(self.NOW), [], status)
        other = Organisation.objects.create(name="No setup yet")
        self.subscribe(org=other)
        self.assertEqual(scheduler.enqueue_due(self.NOW), [])

    def test_factcheck_windows_follow_the_plan(self):
        self.assertEqual(dict(scheduler.due(datetime(2026, 12, 31, tzinfo=dt_tz.utc), "starter"))["factcheck"],
                         "2026-12-f1")
        self.assertEqual(dict(scheduler.due(datetime(2026, 12, 17, 12, tzinfo=dt_tz.utc), "pro"))["factcheck"],
                         "2026-12-f2")
        keys = {dict(scheduler.due(datetime(2026, 12, d, 12, tzinfo=dt_tz.utc), "enterprise"))["factcheck"]
                for d in range(1, 32)}
        self.assertEqual(keys, {f"2026-12-f{i}" for i in range(1, 5)})

    def test_report_for_last_month_only_when_work_was_done(self):
        self.subscribe()
        jan = datetime(2027, 1, 2, 9, tzinfo=dt_tz.utc)
        self.assertNotIn("report", [j.kind for j in scheduler.enqueue_due(jan)])
        ServiceJob.objects.create(organisation=self.org, kind="track", period_key="2026-W50", status="done",
                                  finished_at=datetime(2026, 12, 9, tzinfo=dt_tz.utc))
        self.assertIn(("report", "2026-12"), [(j.kind, j.period_key) for j in scheduler.enqueue_due(jan)])


class LimitTests(Base):
    def test_question_limit_comes_from_the_plan(self):
        self.subscribe(plan="starter")
        add_questions(self.org, [f"question {i}" for i in range(10)])
        with self.assertRaises(LimitError):
            add_questions(self.org, ["one too many"])
        with self.assertRaises(LimitError):
            add_questions(self.org, ["x" * 301])
        self.assertEqual(self.org.tracked_questions.count(), 10)

    def test_no_live_plan_no_questions(self):
        with self.assertRaises(LimitError):
            add_questions(self.org, ["best dentist in Boston"])

    def test_fact_sheet_is_capped_and_validated(self):
        with self.assertRaises(LimitError):
            add_fact(self.org, "", "answer")
        for i in range(12):
            add_fact(self.org, f"q{i}", "a")
        with self.assertRaises(LimitError):
            add_fact(self.org, "q13", "a")


class TrackJobTests(Base):
    def setUp(self):
        super().setUp()
        self.subscribe()
        add_questions(self.org, ["best dentist in Boston", "emergency dentist near me"])

    def test_track_job_stores_answers_summary_and_costs(self):
        self.start(with_engines())
        job = jobs.claim_next() if self.queued("track") else None
        job = jobs.run(job)
        self.assertEqual(job.status, "done", job.error)
        self.assertEqual(job.tracking_answers.count(), 8)                 # 2 questions x 4 assistants
        self.assertTrue(all(a.mentioned and a.cited for a in job.tracking_answers.all()))
        self.assertEqual(job.result["visibility"], 100)
        calls = AICall.objects.filter(job=job)
        self.assertEqual(calls.count(), 8)
        # gpt-6.2-sol: 1000 x $2/M + 200 x $10/M + one search at $10/1,000 = $0.014 = 14,000 micro-USD
        self.assertEqual({c.cost_micro_usd for c in calls}, {14_000})
        self.assertEqual({c.kind for c in calls}, {"track"})

    def test_missing_key_fails_the_job_and_names_it(self):
        keys = dict(KEYS)
        del keys["GEMINI_API_KEY"]
        with mock.patch.dict(os.environ, keys, clear=True):
            job = jobs.run(self._claimed("track"))
        self.assertEqual(job.status, "failed")
        self.assertIn("gemini (GEMINI_API_KEY)", job.error)
        self.assertEqual(job.tracking_answers.count(), 0)

    def test_every_call_failing_fails_the_job_but_keeps_the_errors(self):
        self.start(with_engines(**{fn: fake_engine(fn, error="OpenAI error 404: model not found")
                                   for fn in ENGINE_FUNCS}))
        job = jobs.run(self._claimed("track"))
        self.assertEqual(job.status, "failed")
        self.assertIn("model not found", job.error)
        self.assertEqual(job.tracking_answers.exclude(error="").count(), 8)

    def test_partial_failures_are_counted_not_hidden(self):
        self.start(with_engines(ask_gemini=fake_engine("gemini", error="Gemini error 500")))
        job = jobs.run(self._claimed("track"))
        self.assertEqual(job.status, "done")
        self.assertEqual(job.result["errors"], 2)

    def test_only_the_plan_limit_runs_after_a_downgrade(self):
        TrackedQuestion.objects.bulk_create(TrackedQuestion(organisation=self.org, text=f"extra {i}")
                                            for i in range(10))                     # 12 active, limit 10
        self.start(with_engines())
        job = jobs.run(self._claimed("track"))
        self.assertEqual(job.tracking_answers.values("question_text").distinct().count(), 10)
        self.assertEqual(job.result["over_limit"], 2)

    def test_scheduled_job_is_skipped_once_the_subscription_stops(self):
        Subscription.objects.update(status=Subscription.Status.HALTED)
        self.start(with_engines())
        job = jobs.run(self._claimed("track"))
        self.assertEqual(job.status, "skipped")
        self.assertFalse(AICall.objects.exists())

    def test_no_questions_is_an_actionable_failure(self):
        TrackedQuestion.objects.all().delete()
        job = jobs.run(self._claimed("track"))
        self.assertEqual(job.status, "failed")
        self.assertIn("service questions --add", job.error)

    def test_a_job_is_claimed_by_one_worker_only(self):
        self.queued("track")
        first, second = jobs.claim_next(), jobs.claim_next()
        self.assertIsNotNone(first)
        self.assertIsNone(second)

    def test_interrupted_job_is_failed_not_rerun(self):
        job = self._claimed("track")
        ServiceJob.objects.filter(pk=job.pk).update(started_at=timezone.now() - timedelta(hours=3))
        self.assertEqual(jobs.fail_stale(), 1)
        job.refresh_from_db()
        self.assertEqual(job.status, "failed")
        self.assertIsNone(jobs.claim_next())

    def _claimed(self, kind):
        self.queued(kind)
        return jobs.claim_next()


class OtherJobTests(Base):
    def setUp(self):
        super().setUp()
        self.subscribe()

    def test_factcheck_uses_approved_facts_only_and_records_grading_cost(self):
        Fact.objects.create(organisation=self.org, question="Opening hours?", answer="9-5", approved=True)
        Fact.objects.create(organisation=self.org, question="Unapproved?", answer="x", approved=False)
        self.start(with_engines())

        def grade(*a):
            usage.record("anthropic", "claude-haiku-5-5", 2000, 100)
            return {"verdict": "correct", "explanation": "Matches.", "wrong_claims": []}

        with mock.patch("app.factcheck.grade", side_effect=grade):
            job = jobs.run(jobs.claim_next() if self.queued("factcheck", "2026-12-f1") else None)
        self.assertEqual(job.status, "done", job.error)
        self.assertEqual(job.factcheck_answers.count(), 4)
        self.assertEqual(job.result["accuracy"], 100)
        self.assertEqual(job.ai_calls.filter(provider="anthropic").first().cost_micro_usd, 250)

    def test_audit_plan_stores_audit_and_plan(self):
        audit = {"url": "https://backbaydental.com", "score": 62, "checks": [], "page_text": "We fix teeth."}
        with mock.patch("app.auditor.audit", return_value=audit) as a, \
                mock.patch("app.advisor.action_plan", return_value="## Executive summary\nDo X."):
            job = jobs.run(jobs.claim_next() if self.queued("audit_plan", "2026-12") else None)
        self.assertEqual(job.status, "done", job.error)
        self.assertEqual(a.call_args.kwargs, {"public": True})              # SSRF guard always on
        self.assertEqual(job.result["score"], 62)
        self.assertNotIn("page_text", job.result)
        self.assertIn("Executive summary", job.output_text)

    def test_unreachable_website_fails_with_reason(self):
        with mock.patch("app.auditor.audit", return_value={"url": "https://x", "error": "Could not fetch page (403)"}):
            job = jobs.run(jobs.claim_next() if self.queued("audit_plan", "2026-12") else None)
        self.assertEqual(job.status, "failed")
        self.assertIn("403", job.error)

    def test_monthly_report_summarises_done_jobs(self):
        dec = datetime(2026, 12, 9, tzinfo=dt_tz.utc)
        ServiceJob.objects.create(organisation=self.org, kind="track", period_key="2026-W50", status="done",
                                  finished_at=dec, result={"visibility": 40, "answers": 8, "errors": 0})
        ServiceJob.objects.create(organisation=self.org, kind="audit_plan", period_key="2026-12", status="done",
                                  finished_at=dec, result={"score": 62})
        job = jobs.run(jobs.claim_next() if self.queued("report", "2026-12") else None)
        self.assertEqual(job.status, "done", job.error)
        self.assertEqual(job.result["tracking"][0]["visibility"], 40)
        self.assertEqual(job.result["audit_score"], 62)


class CommandTests(Base):
    def call(self, *args):
        out = io.StringIO()
        call_command("service", *args, stdout=out)
        return out.getvalue()

    def test_changes_need_a_staff_account_and_are_audit_logged(self):
        self.subscribe()
        with self.assertRaises(CommandError):
            self.call("questions", "--org", str(self.org.pk), "--add", "best dentist")
        out = self.call("questions", "--org", str(self.org.pk), "--add", "best dentist",
                        "--staff", "staff@example.com")
        self.assertIn("best dentist", out)
        self.assertTrue(AuditLog.objects.filter(action="service_questions_added", actor=self.staff).exists())

    def test_manual_run_needs_live_plan_or_force(self):
        with self.assertRaises(CommandError):
            self.call("run", "--org", str(self.org.pk), "--kind", "report", "--staff", "staff@example.com")
        out = self.call("run", "--org", str(self.org.pk), "--kind", "report", "--staff", "staff@example.com",
                        "--force")
        self.assertIn("failed - Nothing finished", out)
        job = ServiceJob.objects.get()
        self.assertEqual(job.requested_by, self.staff)
        self.assertTrue(job.period_key.startswith("manual-"))
        self.assertTrue(AuditLog.objects.filter(action="service_job_manual").exists())

    def test_worker_once_queues_and_runs(self):
        self.subscribe()
        add_questions(self.org, ["best dentist in Boston"])
        self.start(with_engines())
        with mock.patch("app.auditor.audit", return_value={"url": "u", "error": "offline"}):
            call_command("run_service_worker", "--once", stdout=io.StringIO())
        statuses = dict(ServiceJob.objects.values_list("kind", "status"))
        self.assertEqual(statuses["track"], "done")
        self.assertEqual(statuses["factcheck"], "failed")                  # no approved facts: says so
        self.assertEqual(statuses["audit_plan"], "failed")


class CostAndUsageTests(SimpleTestCase):
    def test_every_default_model_has_a_price(self):
        for model in (config.CLAUDE_MODEL, config.CLAUDE_FAST_MODEL, config.OPENAI_MODEL,
                      config.PERPLEXITY_MODEL, config.GEMINI_MODEL):
            self.assertIsNotNone(costs.rate_for(model), model)
        self.assertEqual(costs.rate_for("gpt-6.2-sol-2026-11-01"), costs.RATES["gpt-6.2-sol"])
        self.assertIsNone(costs.cost_micro_usd("some-unknown-model", 10, 10, 0))

    def test_retired_models_are_no_longer_the_defaults(self):
        self.assertNotEqual(config.OPENAI_MODEL, "gpt-5")
        self.assertNotEqual(config.GEMINI_MODEL, "gemini-2.5-flash")

    def _post(self, body):
        r = mock.Mock()
        r.json.return_value = body
        r.raise_for_status.return_value = None
        return mock.patch("app.engines.httpx.post", return_value=r)

    def test_openai_usage_and_searches_are_recorded(self):
        body = {"model": "gpt-6.2-sol", "usage": {"input_tokens": 900, "output_tokens": 300},
                "output": [{"type": "web_search_call"}, {"type": "web_search_call"},
                           {"type": "message", "content": [{"type": "output_text", "text": "Hi", "annotations": []}]}]}
        with mock.patch.dict(os.environ, KEYS), self._post(body), usage.collect() as calls:
            engine_mod.ask_openai("q")
        self.assertEqual(calls, [{"provider": "openai", "model": "gpt-6.2-sol", "input_tokens": 900,
                                  "output_tokens": 300, "searches": 2, "usage_missing": False}])

    def test_gemini_counts_thinking_tokens_and_search_queries(self):
        body = {"modelVersion": "gemini-3.5-flash-lite",
                "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 40, "thoughtsTokenCount": 10},
                "candidates": [{"content": {"parts": [{"text": "Hi"}]},
                                "groundingMetadata": {"webSearchQueries": ["a", "b", "c"], "groundingChunks": []}}]}
        with mock.patch.dict(os.environ, KEYS), self._post(body), usage.collect() as calls:
            engine_mod.ask_gemini("q")
        self.assertEqual((calls[0]["output_tokens"], calls[0]["searches"]), (50, 3))

    def test_missing_usage_report_is_flagged_not_guessed(self):
        body = {"choices": [{"message": {"content": "Hi"}}]}
        with mock.patch.dict(os.environ, KEYS), self._post(body), usage.collect() as calls:
            engine_mod.ask_perplexity("q")
        self.assertTrue(calls[0]["usage_missing"])
        self.assertEqual(calls[0]["searches"], 1)

    def test_nothing_is_recorded_outside_a_collection(self):
        usage.record("openai", "gpt-6.2-sol", 1, 1)   # no error, no storage
