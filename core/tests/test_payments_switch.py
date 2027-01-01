"""PAYMENTS_ENABLED=false: the site runs without online payment until Razorpay is approved."""
import os
import subprocess
import sys

from django.conf import settings
from django.contrib.messages import get_messages
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from accounts.models import Membership, Organisation, User
from billing.models import Subscription
from core.models import Order


@override_settings(PAYMENTS_ENABLED=False)
class PaymentsOffTests(TestCase):
    def setUp(self):
        cache.clear()

    def get(self, path, **kw):
        return self.client.get(path, secure=True, **kw)

    def test_plan_buttons_go_to_the_contact_form_with_the_plan_chosen(self):
        html = self.get("/", HTTP_CF_IPCOUNTRY="US").content.decode()
        self.assertNotIn("/app/checkout/", html)
        self.assertIn('href="/contact?plan=Starter%20%E2%80%93%20Monthly"', html)
        self.assertIn('href="/contact?plan=Pro%20%E2%80%93%20Monthly"', html)
        self.assertIn('href="/contact?plan=AI%20Search%20Audit"', html)
        self.assertEqual(html.count(">Get started</a>"), 2)
        self.assertEqual(html.count(">Talk to us</a>"), 1)
        self.assertNotIn('href="/audit"', html)          # the self-serve paid audit is hidden
        for path in ("/pricing", "/services"):
            page = self.get(path).content.decode()
            self.assertNotIn("/app/checkout/", page, path)
            self.assertNotIn('href="/audit"', page, path)
        self.assertNotIn("renew automatically", html)

    def test_checkout_sends_owners_to_the_contact_form_and_creates_nothing(self):
        org = Organisation.objects.create(name="Back Bay Dental")
        user = User.objects.create_user("owner@example.com", "a-long-test-password-1")
        Membership.objects.create(user=user, organisation=org, role=Membership.Role.OWNER)
        self.client.force_login(user)
        r = self.get("/app/checkout/?plan=starter&period=monthly")
        self.assertRedirects(r, "/contact", fetch_redirect_response=False)
        self.assertIn("Online payment isn't open yet", " ".join(str(m) for m in get_messages(r.wsgi_request)))
        r = self.client.post("/app/checkout/", {"plan": "audit", "currency": "USD", "terms": "on"}, secure=True)
        self.assertRedirects(r, "/contact", fetch_redirect_response=False)
        self.assertFalse(Order.objects.exists())
        self.assertFalse(Subscription.objects.exists())

    def test_self_serve_audit_order_is_closed(self):
        for r in (self.get("/audit"), self.client.post("/audit", {"email": "a@example.com"}, secure=True)):
            self.assertRedirects(r, "/contact", fetch_redirect_response=False)
        self.assertFalse(Order.objects.exists())


class PaymentsOnByDefaultTests(TestCase):
    def test_default_keeps_checkout_links(self):
        self.assertTrue(settings.PAYMENTS_ENABLED)
        html = self.client.get("/", secure=True, HTTP_CF_IPCOUNTRY="US").content.decode()
        self.assertIn("/app/checkout/?plan=starter", html)
        self.assertIn('href="/audit"', html)


class ProductionStartsWithoutPaidServicesWhenOffTests(SimpleTestCase):
    def _start(self, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("RAZORPAY_", "ANTHROPIC_"))}
        env.update(APP_ENV="production", DJANGO_SETTINGS_MODULE="topnotch.settings",
                   DJANGO_SECRET_KEY="k" * 60, ALLOWED_HOSTS="example.com", DATABASE_URL="postgres://u:p@h/d",
                   REDIS_URL="redis://h/0", TURNSTILE_SITE_KEY="s", TURNSTILE_SECRET_KEY="s",
                   EMAIL_HOST="smtp.example.com", EMAIL_HOST_USER="u",
                   EMAIL_HOST_PASSWORD="p", DEFAULT_FROM_EMAIL="a@example.com", ALERT_EMAILS="a@example.com",
                   **extra)
        return subprocess.run([sys.executable, "-c", "import django; django.setup()"],
                              env=env, capture_output=True, text=True, cwd=settings.BASE_DIR)

    def test_razorpay_and_anthropic_keys_required_only_while_payments_are_on(self):
        on = self._start()
        self.assertNotEqual(on.returncode, 0)
        self.assertIn("RAZORPAY_KEY_ID", on.stderr)
        self.assertIn("ANTHROPIC_API_KEY", on.stderr)
        off = self._start(PAYMENTS_ENABLED="false")
        self.assertEqual(off.returncode, 0, off.stderr)

    def test_anthropic_key_is_required_once_payments_are_on(self):
        razorpay = {"RAZORPAY_KEY_ID": "k", "RAZORPAY_KEY_SECRET": "k", "RAZORPAY_WEBHOOK_SECRET": "k"}
        without = self._start(**razorpay)
        self.assertNotEqual(without.returncode, 0)
        self.assertIn("ANTHROPIC_API_KEY", without.stderr)
        self.assertEqual(self._start(ANTHROPIC_API_KEY="k", **razorpay).returncode, 0)
