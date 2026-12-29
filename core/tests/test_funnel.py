"""Product analytics (item 36): anonymous funnel events, the staff funnel page, Cloudflare Web Analytics."""
import json
import os
import subprocess
import sys
import time
from unittest import mock

from allauth.mfa.models import Authenticator
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings

from accounts.signals import AUTH_AT
from core import funnel, views_staff
from core.models import AuditLog, FunnelEvent

from .test_public import AUDIT, VALID

TOKEN = "0123456789abcdef0123456789abcdef"


class FunnelRecordTests(TestCase):
    def test_records_only_the_step_product_currency_and_time(self):
        funnel.record("paid", product="search_audit", currency="INR")
        event = FunnelEvent.objects.get()
        self.assertEqual((event.name, event.product, event.currency), ("paid", "search_audit", "INR"))
        fields = {f.name for f in FunnelEvent._meta.get_fields()}
        self.assertEqual(fields, {"id", "name", "product", "currency", "created_at"})   # nothing personal

    def test_bad_events_are_logged_never_raised(self):
        with self.assertLogs("topnotch.funnel", "WARNING"):
            funnel.record("visited_pricing")
        with self.assertLogs("topnotch.funnel", "WARNING"):
            funnel.record("paid", product="owner@example.com")
        with self.assertLogs("topnotch.funnel", "WARNING"), \
                mock.patch.object(FunnelEvent.objects, "create", side_effect=RuntimeError("db down")):
            funnel.record("signup")
        self.assertFalse(FunnelEvent.objects.exists())

    @mock.patch("core.security.verify_turnstile", return_value=True)
    @mock.patch("core.views.run_audit", return_value=dict(AUDIT))
    def test_free_check_records_started_and_completed(self, _audit, _captcha):
        cache.clear()
        self.client.post("/check", VALID, secure=True)
        self.assertEqual(sorted(FunnelEvent.objects.values_list("name", flat=True)),
                         ["check_completed", "check_started"])


class FunnelPageTests(TestCase):
    def sign_in(self, staff: bool):
        user = get_user_model().objects.create_user("s@example.com", "pw-funnel-123456789",
                                                    is_staff=staff)  # gitleaks:allow (made-up test password)
        Authenticator.objects.create(user=user, type=Authenticator.Type.TOTP, data={"secret": "x"})
        self.client.force_login(user)
        session = self.client.session
        session[AUTH_AT] = int(time.time())
        session.save()
        return user

    def test_staff_see_counts_and_conversion(self):
        for name, n in (("check_started", 10), ("check_completed", 8), ("signup", 2)):
            for _ in range(n):
                funnel.record(name)
        funnel.record("paid", product="starter", currency="USD")
        user = self.sign_in(staff=True)
        response = self.client.get("/staff/funnel/", secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "(80%)")       # 8 of 10 completed the check
        self.assertContains(response, "(25%)")       # 2 of 8 signed up
        self.assertTrue(set(views_staff.FUNNEL_PREVIOUS) | {"check_started"} == set(FunnelEvent.Name.values))
        self.assertContains(response, "starter")
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertTrue(AuditLog.objects.filter(action="staff_viewed_funnel", actor=user).exists())

    def test_others_get_404(self):
        self.sign_in(staff=False)
        self.assertEqual(self.client.get("/staff/funnel/", secure=True).status_code, 404)


class WebAnalyticsTests(TestCase):
    def test_off_by_default(self):
        response = self.client.get("/", secure=True)
        self.assertNotContains(response, "cloudflareinsights")
        self.assertNotIn("cloudflareinsights", response["Content-Security-Policy"])

    @override_settings(CLOUDFLARE_WEB_ANALYTICS_TOKEN=TOKEN)
    def test_on_public_pages_only(self):
        self.assertContains(self.client.get("/", secure=True), f'data-cf-beacon=\'{{"token": "{TOKEN}"}}\'')
        from types import SimpleNamespace

        from topnotch.analytics import web_analytics_token
        for path in ("/check/abc", "/audit/r/abc", "/audit/pay/abc", "/account/", "/app/", "/staff/funnel/"):
            self.assertEqual(web_analytics_token(SimpleNamespace(path=path)), "", path)
        self.assertEqual(web_analytics_token(SimpleNamespace(path="/contact")), TOKEN)

    @override_settings(CLOUDFLARE_WEB_ANALYTICS_TOKEN=TOKEN, IS_STAGING=True)
    def test_never_on_staging(self):
        self.assertNotContains(self.client.get("/", secure=True), "cloudflareinsights")

    def test_csp_allows_exactly_the_beacon_when_on(self):
        code = ("import json, django; django.setup(); from django.conf import settings; "
                "print(json.dumps(settings.CONTENT_SECURITY_POLICY['DIRECTIVES'], default=str))")
        env = {**os.environ, "DJANGO_SETTINGS_MODULE": "topnotch.settings_test",
               "CLOUDFLARE_WEB_ANALYTICS_TOKEN": TOKEN}
        out = subprocess.run([sys.executable, "-c", code], env=env, cwd=settings.BASE_DIR, capture_output=True,
                             text=True, check=True, timeout=120).stdout
        directives = json.loads(out.strip().splitlines()[-1])
        self.assertIn("https://static.cloudflareinsights.com", directives["script-src"])
        self.assertIn("https://cloudflareinsights.com", directives["connect-src"])
        env["CLOUDFLARE_WEB_ANALYTICS_TOKEN"] = "not-a-token"
        bad = subprocess.run([sys.executable, "-c", code], env=env, cwd=settings.BASE_DIR, capture_output=True,
                             text=True, timeout=120)
        self.assertNotEqual(bad.returncode, 0)
