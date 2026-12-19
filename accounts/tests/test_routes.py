"""Rule 2: every URL needs a login unless it is listed here as public on purpose.

Adding a URL fails this test until it is either protected or added to PUBLIC with a reason.
"""
from django.conf import settings
from django.core.cache import cache
from django.test import TestCase
from django.urls import URLPattern, URLResolver, get_resolver

from accounts.forms import LengthLimited

PUBLIC = {
    # Public site, paid audit and webhooks (core/urls.py; tested in core/tests).
    "landing", "free_check", "check_result", "contact", "legal", "audit_order", "audit_pay",
    "audit_callback", "audit_report", "razorpay_webhook", "robots_txt", "healthz",
    # Signing in, up and out, and the code steps that follow (they need a pending sign-in in the session).
    "account_login", "account_signup", "account_logout", "account_inactive",
    "account_reset_password", "account_confirm_password_reset_code", "account_complete_password_reset",
    "account_password_reset_completed", "account_request_login_code", "account_confirm_login_code",
    "account_email_verification_sent", "mfa_authenticate",
}


def named_patterns(patterns=None, prefix=""):
    for p in patterns if patterns is not None else get_resolver().url_patterns:
        if isinstance(p, URLResolver):
            yield from named_patterns(p.url_patterns, prefix + str(p.pattern))
        elif isinstance(p, URLPattern):
            yield p.name, prefix + str(p.pattern)


class RouteAuthTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_every_private_url_redirects_anonymous_visitors_to_sign_in(self):
        private = [(name, route) for name, route in named_patterns() if name not in PUBLIC]
        self.assertTrue(private)
        for name, route in private:
            self.assertNotIn("<", route, f"{name}: add a test for this parameterised private route")
            response = self.client.get("/" + route.lstrip("^").rstrip("$"), secure=True)
            self.assertEqual(response.status_code, 302, name)
            self.assertTrue(response["Location"].startswith("/account/login/"), f"{name} -> {response['Location']}")

    def test_every_url_has_a_name(self):
        self.assertFalse([route for name, route in named_patterns() if not name])

    def test_public_urls_still_exist(self):
        names = {name for name, _ in named_patterns()}
        self.assertFalse(PUBLIC - names)


class FormLimitTests(TestCase):
    def test_every_allauth_form_has_length_limits(self):
        from django.utils.module_loading import import_string
        for path in [*settings.ACCOUNT_FORMS.values(), *settings.MFA_FORMS.values()]:
            self.assertTrue(issubclass(import_string(path), LengthLimited), path)
