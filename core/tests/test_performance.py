"""Performance data (item 33): each AI call's duration and outcome, and each background job's duration."""
from types import SimpleNamespace

from django.test import SimpleTestCase, TestCase

from accounts.models import Organisation
from core import ai_budget
from core.models import AiSpend
from topnotch import celery as celery_module


class AiLatencyTests(TestCase):
    def setUp(self):
        self.org = Organisation.objects.create(name="Clinic L")

    def _call(self, reply=True):
        with ai_budget.ai_call("paid_audit_report", "claude-haiku-5-5", organisation=self.org,
                               max_output_tokens=1000, prompt_chars=3000) as usage:
            if reply:
                usage.record(1000, 500)
            else:
                raise TimeoutError("no reply")

    def test_successful_call_keeps_its_duration(self):
        with self.assertLogs("topnotch.ai_budget", "INFO") as logs:
            self._call()
        row = AiSpend.objects.get()
        self.assertTrue(row.succeeded)
        self.assertIsNotNone(row.latency_ms)
        self.assertGreaterEqual(row.latency_ms, 0)
        record = next(r for r in logs.records if getattr(r, "latency_ms", None) is not None)
        self.assertEqual(record.ai_model, "claude-haiku-5-5")
        self.assertTrue(record.succeeded)

    def test_failed_call_is_marked_failed_and_costs_nothing(self):
        with self.assertLogs("topnotch.ai_budget", "INFO"), self.assertRaises(TimeoutError):
            self._call(reply=False)
        row = AiSpend.objects.get()
        self.assertFalse(row.succeeded)
        self.assertEqual(row.cost_microusd, 0)
        self.assertIsNotNone(row.latency_ms)


class JobDurationTests(SimpleTestCase):
    def test_each_job_logs_its_duration_and_outcome(self):
        task = SimpleNamespace(name="core.tasks.generate_report", request=SimpleNamespace())
        celery_module._start_task_context(task_id="j1", task=task)
        with self.assertLogs("topnotch.jobs", "INFO") as logs:
            celery_module._end_task_context(task_id="j1", task=task, state="SUCCESS")
        record = logs.records[0]
        self.assertEqual(record.job, "core.tasks.generate_report")
        self.assertEqual(record.outcome, "SUCCESS")
        self.assertIsInstance(record.duration_ms, float)
