"""/readyz: every part the site depends on, for the uptime monitor (production readiness item 30)."""
import time
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings

from core import ai_breaker, health, tasks


@override_settings(AUDIT_REPORT_MODEL="model-a", AUDIT_REPORT_FALLBACK_MODEL="model-b")
class ReadyzTests(TestCase):
    def setUp(self):
        cache.clear()
        tasks.worker_heartbeat()                # what the worker's beat does every minute

    def get(self):
        return self.client.get("/readyz", secure=True)

    def test_ready_when_everything_works(self):
        r = self.get()
        self.assertEqual((r.status_code, r.content), (200, b"ok"))

    def test_a_silent_worker_is_not_ready(self):
        cache.set(health.HEARTBEAT_KEY, time.time() - health.WORKER_STALE_SECONDS - 1)
        self.assert_unavailable("worker")
        cache.delete(health.HEARTBEAT_KEY)
        self.assert_unavailable("worker")

    @override_settings(JOBS_NEED_WORKER=False)
    def test_no_worker_needed_when_jobs_run_in_the_request(self):     # Vercel: no worker exists
        cache.delete(health.HEARTBEAT_KEY)
        r = self.get()
        self.assertEqual((r.status_code, r.content), (200, b"ok"))

    def test_pending_migrations_are_not_ready(self):
        with mock.patch("core.health.MigrationExecutor") as executor:
            executor.return_value.migration_plan.return_value = [("app", "0099")]
            self.assert_unavailable("migrations_pending")

    def test_database_failure_is_not_ready(self):
        with mock.patch("core.health.connection", **{"cursor.side_effect": RuntimeError("down")}):
            self.assert_unavailable("database")

    def test_ai_is_not_ready_only_when_every_model_is_switched_off(self):
        cache.set(ai_breaker._open_key("model-a"), 1)
        self.assertEqual(self.get().status_code, 200)      # the fallback model still writes reports
        cache.set(ai_breaker._open_key("model-b"), 1)
        self.assert_unavailable("ai_models")

    def test_never_calls_claude_and_only_answers_get(self):
        with mock.patch("core.llm.structured") as claude:
            self.get()
        claude.assert_not_called()
        self.assertEqual(self.client.post("/readyz", secure=True).status_code, 405)

    def test_rate_limited(self):
        for _ in range(60):
            self.get()
        self.assertEqual(self.get().status_code, 429)

    def assert_unavailable(self, reason):
        with self.assertLogs("topnotch.health", "ERROR") as logs:
            r = self.get()
        self.assertEqual((r.status_code, r.content), (503, b"unavailable"))
        self.assertIn(reason, logs.output[0])

    def test_the_heartbeat_is_scheduled_every_minute(self):
        from django.conf import settings
        job = settings.CELERY_BEAT_SCHEDULE["worker-heartbeat"]
        self.assertEqual((job["task"], job["schedule"]), ("core.tasks.worker_heartbeat", 60.0))
