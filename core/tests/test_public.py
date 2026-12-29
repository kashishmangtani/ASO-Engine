from unittest import mock

from django.core.cache import cache
from django.test import TestCase

from core.models import Lead

AUDIT = {
    "url": "https://example.com/", "score": 60, "bots": {"GPTBot": True},
    "checks": [
        {"category": "Content", "name": "Single clear H1", "passed": True, "weight": 4, "detail": "1 H1", "fix": ""},
        {"category": "Metadata", "name": "HTTPS", "passed": False, "weight": 3, "detail": "<b>http</b>", "fix": "Use HTTPS"},
    ],
    "page_text": "should not be stored",
}
VALID = {"website": "example.com", "email": "owner@example.com", "name": "Back Bay <Derm>",
         "cf-turnstile-response": "tok"}


class PublicSiteTests(TestCase):
    def setUp(self):
        cache.clear()

    def get(self, path, **kw):
        return self.client.get(path, secure=True, **kw)

    def post(self, path, data, **kw):
        return self.client.post(path, data, secure=True, **kw)

    def test_http_redirects_to_https(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 301)
        self.assertTrue(r["Location"].startswith("https://"))

    def test_landing_renders_with_security_headers(self):
        r = self.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "/static/site/site.css")
        csp = r["Content-Security-Policy"]
        self.assertIn("script-src 'self' https://challenges.cloudflare.com", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertNotIn("unsafe-inline' https://challenges", csp)
        self.assertIn("max-age=63072000", r["Strict-Transport-Security"])
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")
        self.assertEqual(r["X-Frame-Options"], "DENY")
        self.assertEqual(r["Referrer-Policy"], "strict-origin-when-cross-origin")
        self.assertIn("camera=()", r["Permissions-Policy"])
        self.assertNotIn("Server", r)

    def test_forms_carry_csrf_captcha_and_honeypot(self):
        for path in ("/", "/contact"):          # the free check (home) and the contact form
            html = self.get(path).content.decode()
            self.assertEqual(html.count('name="csrfmiddlewaretoken"'), 1, path)
            self.assertEqual(html.count('class="cf-turnstile"'), 1, path)
            self.assertEqual(html.count('class="hp"'), 1, path)
            self.assertIn("challenges.cloudflare.com/turnstile", html)

    def test_marketing_pages_are_public_and_carry_no_inline_script_or_style(self):
        for path in ("/", "/how-it-works", "/services", "/pricing", "/faq", "/contact"):
            r = self.get(path)
            self.assertEqual(r.status_code, 200, path)
            html = r.content.decode()
            self.assertNotRegex(html, r"<script(?![^>]*\bsrc=)[^>]*>", path)     # CSP: no inline scripts
            self.assertNotIn(" style=", html, path)
            self.assertIn('aria-current="page"', html, path)
        self.assertEqual(self.get("/blog").status_code, 404)

    def test_post_without_csrf_token_is_rejected(self):
        c = self.client_class(enforce_csrf_checks=True)
        r = c.post("/check", VALID, secure=True)
        self.assertEqual(r.status_code, 403)

    @mock.patch("core.security.verify_turnstile", return_value=True)
    @mock.patch("core.views.run_audit", return_value=dict(AUDIT))
    def test_free_check_stores_result_and_shows_report(self, audit, _captcha):
        r = self.post("/check", VALID)
        self.assertEqual(r.status_code, 302)
        audit.assert_called_once_with("example.com", public=True)   # SSRF guard on
        lead = Lead.objects.get()
        self.assertEqual(lead.score, 60)
        self.assertNotIn("page_text", lead.audit_data)
        self.assertGreaterEqual(len(lead.token), 16)
        page = self.get(r["Location"])
        self.assertContains(page, "Partly visible")
        self.assertContains(page, "Back Bay &lt;Derm&gt;")              # autoescaped
        self.assertNotContains(page, "<b>http</b>")
        self.assertContains(page, 'class="q-item"', count=2)

    @mock.patch("core.views.run_audit")
    def test_honeypot_blocks_bots(self, audit):
        r = self.post("/check", {**VALID, "company_url": "http://spam"})
        self.assertIn("error=captcha", r["Location"])
        audit.assert_not_called()

    @mock.patch("core.views.run_audit")
    def test_captcha_required_in_production(self, audit):
        with mock.patch("core.security.httpx.post") as post:
            post.return_value.json.return_value = {"success": False}
            r = self.post("/check", VALID)
        self.assertIn("error=captcha", r["Location"])
        audit.assert_not_called()

    @mock.patch("core.views.run_audit")
    def test_invalid_input_rejected_without_reflecting_it(self, audit):
        r = self.post("/check", {**VALID, "website": "<script>alert(1)</script>"})
        self.assertEqual(r["Location"], "/?error=invalid#check")
        r = self.post("/check", {**VALID, "website": "a" * 400 + ".com"})
        self.assertEqual(r["Location"], "/?error=invalid#check")
        audit.assert_not_called()
        page = self.get("/?error=<script>x</script>")
        self.assertNotContains(page, "<script>x</script>")

    @mock.patch("core.security.verify_turnstile", return_value=True)
    @mock.patch("core.views.run_audit", return_value=dict(AUDIT))
    def test_free_check_is_rate_limited(self, _audit, _captcha):
        for _ in range(5):
            self.post("/check", VALID)
        r = self.post("/check", VALID)
        self.assertEqual(r.status_code, 429)
        self.assertTrue(0 < int(r["Retry-After"]) <= 3600)
        self.assertContains(r, "Please wait a moment", status_code=429)
        self.assertEqual(Lead.objects.count(), 5)

    def test_report_tokens_are_validated(self):
        self.assertEqual(self.get("/check/short").status_code, 404)
        self.assertEqual(self.get("/check/" + "a" * 20).status_code, 404)
        contact = Lead.objects.create(email="a@example.com", source="contact")
        self.assertEqual(self.get(f"/check/{contact.token}").status_code, 404)   # only free-check results

    @mock.patch("core.security.verify_turnstile", return_value=True)
    def test_contact_whitelists_plan(self, _captcha):
        self.post("/contact", {"email": "a@example.com", "plan": "Made up plan", "cf-turnstile-response": "t"})
        self.post("/contact", {"email": "b@example.com", "plan": "AI Search Audit", "cf-turnstile-response": "t"})
        sources = sorted(Lead.objects.values_list("source", flat=True))
        self.assertEqual(sources, ["contact", "contact – AI Search Audit"])

    def test_robots_and_healthz(self):
        robots = self.get("/robots.txt").content.decode()
        for p in ("/app/", "/account/", "/portal/", "/check/"):
            self.assertIn(f"Disallow: {p}", robots)
        self.assertEqual(self.get("/healthz").content, b"ok")

    def test_errors_never_show_stack_traces(self):
        r = self.get("/no-such-page")
        self.assertEqual(r.status_code, 404)
        self.assertNotIn(b"Traceback", r.content)
