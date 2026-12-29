"""Structured logs: request IDs, one line per request, no secrets or emails in what is written (item 31)."""
import json
import logging
import sys
from types import SimpleNamespace

from django.conf import settings
from django.test import SimpleTestCase, TestCase

from topnotch import celery as celery_module
from topnotch.observability import (
    REQUEST_ID_HEADER,
    ContextFilter,
    JsonFormatter,
    ScrubFilter,
    TextFormatter,
    request_id_var,
    scrub,
)

FAKE_KEY = "sk-ant-" + "a1b2c3d4" * 4


class ScrubTests(SimpleTestCase):
    def test_blanks_emails_tokens_and_keys(self):
        text = scrub(f"user jane.doe@clinic.example used key {FAKE_KEY} with Authorization: Bearer abcdefgh12345678 "
                     "and password=hunter2hunter2 token: 'xyzxyzxyz'")
        for leaked in ("jane.doe@clinic.example", FAKE_KEY, "abcdefgh12345678", "hunter2hunter2", "xyzxyzxyz"):
            self.assertNotIn(leaked, text)
        self.assertIn("[email]", text)
        self.assertIn("[redacted]", text)

    def test_leaves_ordinary_text_alone(self):
        self.assertEqual(scrub("report 42 finished in 3.2 s for order TN-1234"),
                         "report 42 finished in 3.2 s for order TN-1234")


def _record(msg, *args, exc_info=None):
    return logging.LogRecord("topnotch.test", logging.ERROR, __file__, 1, msg, args, exc_info)


class FormatterTests(SimpleTestCase):
    def _exc_info(self):
        try:
            raise ValueError(f"login failed for owner@example.com with {FAKE_KEY}")
        except ValueError:
            return sys.exc_info()

    def test_json_line_has_context_and_no_secrets(self):
        record = _record("sent code to %s", "owner@example.com", exc_info=self._exc_info())
        token = request_id_var.set("req-12345678")
        try:
            ContextFilter().filter(record)
        finally:
            request_id_var.reset(token)
        ScrubFilter().filter(record)
        formatter = JsonFormatter("%(asctime)s %(levelname)s %(name)s %(message)s %(request_id)s %(user_id)s",
                                  rename_fields={"asctime": "time", "levelname": "level", "name": "logger"})
        line = formatter.format(record)
        data = json.loads(line)
        self.assertEqual(data["level"], "ERROR")
        self.assertEqual(data["logger"], "topnotch.test")
        self.assertEqual(data["request_id"], "req-12345678")
        self.assertEqual(data["message"], "sent code to [email]")
        self.assertNotIn("owner@example.com", line)
        self.assertNotIn(FAKE_KEY, line)
        self.assertIn("ValueError", data["exc_info"])

    def test_extra_fields_are_dropped_or_scrubbed(self):
        record = _record("Internal Server Error: /")
        record.request = SimpleNamespace(path="/", query="?email=private@example.com")
        record.data = {"kwargs": {"email": "private@example.com"}, "runtime": 0.5}
        ContextFilter().filter(record)
        ScrubFilter().filter(record)
        line = JsonFormatter("%(levelname)s %(message)s").format(record)
        data = json.loads(line)
        self.assertNotIn("request", data)
        self.assertNotIn("log_template", data)
        self.assertEqual(data["data"], {"kwargs": {"email": "[email]"}, "runtime": 0.5})
        self.assertNotIn("private@example.com", line)

    def test_text_traceback_is_scrubbed(self):
        record = _record("boom", exc_info=self._exc_info())
        ContextFilter().filter(record)
        ScrubFilter().filter(record)
        text = TextFormatter("%(levelname)s [%(request_id)s] %(message)s").format(record)
        self.assertNotIn(FAKE_KEY, text)
        self.assertNotIn("owner@example.com", text)

    def test_scrub_keeps_the_template_for_alert_grouping(self):
        record = _record("order %s failed", 17)
        ScrubFilter().filter(record)
        ScrubFilter().filter(record)        # the second handler's filter sees the same record
        self.assertEqual(record.getMessage(), "order 17 failed")
        self.assertEqual(record.log_template, "order %s failed")

    def test_production_logs_are_json(self):
        self.assertEqual(settings.LOG_FORMAT, "json")
        self.assertEqual(settings.MIDDLEWARE[0], "topnotch.observability.RequestLogMiddleware")
        for handler in ("console", "alerts"):
            self.assertEqual(settings.LOGGING["handlers"][handler]["filters"], ["context", "scrub"])


class RequestLogTests(TestCase):
    def test_every_response_has_a_request_id(self):
        response = self.client.get("/", secure=True)
        self.assertRegex(response[REQUEST_ID_HEADER], r"^[0-9a-f]{32}$")

    def test_safe_incoming_id_is_kept_and_unsafe_one_replaced(self):
        kept = self.client.get("/", secure=True, headers={REQUEST_ID_HEADER: "edge-abc12345"})
        self.assertEqual(kept[REQUEST_ID_HEADER], "edge-abc12345")
        replaced = self.client.get("/", secure=True, headers={REQUEST_ID_HEADER: "bad id\nwith newline"})
        self.assertRegex(replaced[REQUEST_ID_HEADER], r"^[0-9a-f]{32}$")

    def test_one_line_per_request_with_the_url_pattern_not_the_token(self):
        with self.assertLogs("topnotch.request", "INFO") as logs:
            self.client.get("/check/secret-report-token-123", secure=True)
        record = logs.records[-1]
        self.assertEqual(record.path, "/check/<str:token>")
        self.assertEqual(record.method, "GET")
        self.assertIsInstance(record.duration_ms, float)
        self.assertNotIn("secret-report-token-123", record.getMessage())

    def test_unknown_paths_lose_control_characters(self):
        with self.assertLogs("topnotch.request", "INFO") as logs:
            self.client.get("/no-such-page%0Afake-line", secure=True)
        self.assertNotIn("\n", logs.records[-1].path)
        self.assertEqual(logs.records[-1].status, 404)

    def test_health_checks_are_not_logged(self):
        logger = logging.getLogger("topnotch.request")
        with self.assertNoLogs(logger, "INFO"):
            self.client.get("/healthz", secure=True)


class TaskContextTests(SimpleTestCase):
    def test_worker_uses_the_request_id_that_queued_the_job(self):
        task = SimpleNamespace(request=SimpleNamespace(request_id="req-from-web-1"))
        celery_module._start_task_context(task_id="t1", task=task)
        try:
            self.assertEqual(request_id_var.get(), "req-from-web-1")
        finally:
            celery_module._end_task_context(task_id="t1")
        self.assertEqual(request_id_var.get(), "")

    def test_scheduled_jobs_get_their_own_id(self):
        task = SimpleNamespace(request=SimpleNamespace())
        celery_module._start_task_context(task_id="t2", task=task)
        try:
            self.assertRegex(request_id_var.get(), r"^[0-9a-f]{32}$")
        finally:
            celery_module._end_task_context(task_id="t2")

    def test_queued_message_carries_the_id(self):
        headers = {}
        token = request_id_var.set("req-abcdefgh")
        try:
            celery_module._send_request_id(headers=headers)
        finally:
            request_id_var.reset(token)
        self.assertEqual(headers, {"request_id": "req-abcdefgh"})
