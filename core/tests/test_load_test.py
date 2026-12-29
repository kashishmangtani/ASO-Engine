"""scripts/load_test.py (docs/load-test.md): staging only, capped, GET-only, and it reports failures honestly."""
import importlib.util
import io
from contextlib import redirect_stdout

import httpx2 as httpx
from django.conf import settings
from django.test import SimpleTestCase

spec = importlib.util.spec_from_file_location("load_test", settings.BASE_DIR / "scripts" / "load_test.py")
load = importlib.util.module_from_spec(spec)
spec.loader.exec_module(load)


def factory(status=200, seen=None):
    def handle(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.add(request.method)
        return httpx.Response(status, content=b"ok")
    return lambda: httpx.Client(transport=httpx.MockTransport(handle))


def run(argv, client_factory):
    out = io.StringIO()
    with redirect_stdout(out):
        code = load.main(argv, client_factory=client_factory)
    return code, out.getvalue()


class LoadTestScriptTests(SimpleTestCase):
    def test_only_test_environments_are_allowed(self):
        for url in ("https://staging.example.com", "https://dev.example.com", "http://localhost:8000",
                    "https://app.staging.example.com"):
            self.assertTrue(load.allowed_target(url), url)
        for url in ("https://example.com", "https://www.example.com", "https://staging-example.com",
                    "http://staging.example.com", "ftp://staging.example.com", "https://example.staging"):
            self.assertFalse(load.allowed_target(url), url)

    def test_refuses_production_and_oversized_runs(self):
        self.assertEqual(run(["https://example.com", "--seconds", "1"], factory())[0], 2)
        self.assertEqual(run(["https://staging.example.com", "--users", "500"], factory())[0], 2)
        self.assertEqual(run(["https://staging.example.com", "--seconds", "100000"], factory())[0], 2)

    def test_a_healthy_site_passes_and_only_pages_are_read(self):
        seen = set()
        code, out = run(["https://staging.example.com", "--users", "3", "--seconds", "1"], factory(seen=seen))
        self.assertEqual(code, 0, out)
        self.assertEqual(seen, {"GET"})
        self.assertIn("PASS", out)
        self.assertIn("/healthz", out)

    def test_errors_make_it_fail(self):
        code, out = run(["https://staging.example.com", "--users", "2", "--seconds", "1"], factory(status=503))
        self.assertEqual(code, 1)
        self.assertIn("FAIL", out)
