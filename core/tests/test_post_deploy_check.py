"""scripts/post_deploy_check.py run against this app (production readiness item 21).

The checker's HTTP calls are answered by Django's test client, so every check is proven to pass on a correct
build, and a broken one makes it fail (which is what triggers the rollback in scripts/deploy.sh)."""
import importlib.util
import io
from contextlib import redirect_stdout

import httpx2 as httpx
from django.conf import settings
from django.core.cache import cache
from django.test import Client, TestCase, override_settings

spec = importlib.util.spec_from_file_location("post_deploy_check", settings.BASE_DIR / "scripts" / "post_deploy_check.py")
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


def through_django(django_client, broken_path=None):
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == broken_path:
            return httpx.Response(503, content=b"unavailable")
        method = getattr(django_client, request.method.lower())
        headers = {k: v for k, v in request.headers.items() if k.lower() not in {"host", "content-length"}}
        host = request.headers.get("host", request.url.host)
        kwargs = {"secure": request.url.scheme == "https", "HTTP_HOST": host,
                  **{"HTTP_" + k.upper().replace("-", "_"): v for k, v in headers.items()}}
        if request.method == "POST":
            response = method(request.url.raw_path.decode(), data=request.content.decode(),
                              content_type=request.headers.get("content-type", ""), **kwargs)
        else:
            response = method(request.url.raw_path.decode(), **kwargs)
        return httpx.Response(response.status_code, headers=dict(response.items()), content=response.content)
    return httpx.Client(transport=httpx.MockTransport(handle), follow_redirects=False)


@override_settings(TURNSTILE_SITE_KEY="1x00000000000000000000AA", ALLOWED_HOSTS=["site.example"])
class PostDeployCheckTests(TestCase):
    def setUp(self):
        cache.clear()

    def run_checks(self, broken_path=None):
        out = io.StringIO()
        with redirect_stdout(out):
            code = checker.main("https://site.example",
                                through_django(Client(enforce_csrf_checks=True), broken_path))
        return code, out.getvalue()

    def test_every_check_passes_on_a_correct_build(self):
        code, out = self.run_checks()
        self.assertEqual(code, 0, out)
        self.assertNotIn("FAIL", out)
        for name in ("Admin /staff/ai-spend/ requires login", "Health check is ok", "Free check form has its CAPTCHA", "Sign-in page loads",
                     "Legal page /privacy loads", "robots.txt hides staff pages"):
            self.assertIn("PASS  " + name, out)

    def test_a_broken_health_check_fails_the_deploy(self):
        code, out = self.run_checks(broken_path="/healthz")
        self.assertEqual(code, 1)
        self.assertIn("FAIL  Health check is ok", out)

    def test_refuses_a_plain_http_address(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(checker.main("http://site.example"), 2)


class DeployAlertTests(TestCase):
    def test_rollback_alert_names_both_versions(self):
        from django.core.management import call_command
        with self.assertLogs("topnotch.deploy", "ERROR") as logs:
            call_command("deploy_alert", "--failed", "a" * 40, "--restored", "b" * 40, "--reason", "checks")
        self.assertIn("rolled back to bbbbbbbbbbbb", logs.output[0])
        self.assertIn("post-deploy checks failed", logs.output[0])

    def test_failed_rollback_says_the_site_needs_attention(self):
        from django.core.management import call_command
        with self.assertLogs("topnotch.deploy", "ERROR") as logs:
            call_command("deploy_alert", "--failed", "a" * 40, "--restored", "none", "--reason", "health")
        self.assertIn("needs attention", logs.output[0])

    def test_rejects_anything_but_commit_ids_and_known_reasons(self):
        from django.core.management import CommandError, call_command
        for args in (["--failed", "main", "--restored", "none", "--reason", "checks"],
                     ["--failed", "a" * 40, "--restored", "none", "--reason", "<script>"]):
            with self.assertRaises((CommandError, SystemExit)):
                call_command("deploy_alert", *args)
