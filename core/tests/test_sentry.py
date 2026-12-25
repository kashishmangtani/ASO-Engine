"""Error tracking: Sentry gets no personal data; browser errors are accepted only in a strict shape (item 32)."""
import json
from unittest import mock

from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, TestCase, override_settings

from topnotch import sentry
from topnotch.observability import request_id_var

FAKE_KEY = "sk-ant-" + "z9y8x7w6" * 4


class SentryPrivacyTests(SimpleTestCase):
    def test_off_without_a_dsn(self):
        with mock.patch("sentry_sdk.init") as init:
            self.assertFalse(sentry.init("", "production", "abc"))
        init.assert_not_called()

    def test_dsn_must_be_https(self):
        with self.assertRaises(ImproperlyConfigured):
            sentry.init("http://key@o1.ingest.sentry.io/1", "production", "abc")

    def test_init_turns_off_personal_data(self):
        with mock.patch("sentry_sdk.init") as init:
            self.assertTrue(sentry.init("https://key@o1.ingest.sentry.io/1", "staging", "abc123"))
        options = init.call_args.kwargs
        self.assertEqual(options["environment"], "staging")
        self.assertEqual(options["release"], "abc123")
        self.assertEqual(options["max_request_body_size"], "never")
        collection = options["data_collection"]
        self.assertFalse(collection["user_info"])
        self.assertFalse(collection["stack_frame_variables"])
        self.assertFalse(collection["database_query_data"])
        self.assertEqual(collection["http_bodies"], [])
        self.assertEqual(collection["gen_ai"], {"inputs": False, "outputs": False})
        for key in ("cookies", "url_query_params"):
            self.assertEqual(collection[key], {"mode": "off"})
        self.assertEqual(collection["http_headers"], {"request": {"mode": "off"}})

    def test_sample_rate_is_validated(self):
        with mock.patch.dict("os.environ", {"SENTRY_TRACES_SAMPLE_RATE": "2"}), self.assertRaises(ImproperlyConfigured):
            sentry.traces_rate()
        with mock.patch.dict("os.environ", {"SENTRY_TRACES_SAMPLE_RATE": "0.25"}):
            self.assertEqual(sentry.traces_rate(), 0.25)

    def test_before_send_strips_and_scrubs(self):
        event = {
            "user": {"email": "owner@example.com"},
            "request": {"url": "https://site.test/check?email=owner@example.com", "data": {"password": "x"},
                        "cookies": {"sessionid": "s"}, "headers": {"Authorization": "Bearer abcdefgh12345678"},
                        "query_string": "email=owner@example.com", "method": "GET"},
            "logentry": {"message": "Sent code to %s", "params": ["owner@example.com"]},
            "exception": {"values": [{"type": "ValueError", "value": f"bad key {FAKE_KEY}"}]},
            "breadcrumbs": {"values": [{"message": "emailed owner@example.com", "data": {"to": "owner@example.com"}}]},
        }
        token = request_id_var.set("req-777777777")
        try:
            result = sentry.before_send(event)
        finally:
            request_id_var.reset(token)
        text = json.dumps(result)
        self.assertNotIn("owner@example.com", text)
        self.assertNotIn(FAKE_KEY, text)
        self.assertNotIn("abcdefgh12345678", text)
        self.assertNotIn("user", result)
        self.assertEqual(result["request"], {"url": "https://site.test/check", "method": "GET"})
        self.assertEqual(result["tags"]["request_id"], "req-777777777")


def _error(**overrides):
    body = {"message": "TypeError: x is undefined", "source": "/static/app.js", "line": 12, "column": 5,
            "page": "/check"}
    body.update(overrides)
    return body


class ClientErrorTests(TestCase):
    url = "/client-errors"

    def setUp(self):
        cache.clear()

    def post(self, body, content_type="application/json"):
        data = body if isinstance(body, (str, bytes)) else json.dumps(body)
        return self.client.post(self.url, data, content_type=content_type, secure=True)

    def test_valid_report_is_logged_and_nothing_is_reflected(self):
        with self.assertLogs("topnotch.client", "WARNING") as logs:
            response = self.post(_error(message="failed for owner@example.com"))
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        self.assertIn("/static/app.js:12:5", logs.output[0])
        self.assertNotIn("owner@example.com", logs.output[0])

    def test_rejects_bad_shapes(self):
        for body in (_error(source="https://evil.test/x.js"), _error(page="javascript:alert(1)"),
                     _error(message="x" * 301), _error(line=-1), {"message": "only this"}, [1, 2], "not json"):
            self.assertEqual(self.post(body).status_code, 400, body)

    def test_rejects_wrong_type_large_body_and_get(self):
        self.assertEqual(self.post(_error(), content_type="text/plain").status_code, 400)
        self.assertEqual(self.post(_error(message="x" * 290, pad="y" * 5000)).status_code, 400)
        self.assertEqual(self.client.get(self.url, secure=True).status_code, 405)

    def test_rate_limited(self):
        codes = [self.post(_error()).status_code for _ in range(21)]
        self.assertEqual(codes[:20], [204] * 20)
        self.assertEqual(codes[20], 429)

    @override_settings(SENTRY_ENABLED=True)
    def test_sent_to_sentry_when_enabled(self):
        with mock.patch("sentry_sdk.capture_message") as capture, self.assertLogs("topnotch.client", "WARNING"):
            self.post(_error())
        message = capture.call_args.args[0]
        self.assertIn("TypeError: x is undefined", message)
        self.assertEqual(capture.call_args.kwargs["level"], "error")
