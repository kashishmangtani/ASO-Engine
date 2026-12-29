"""Rule 2: every URL needs a login unless it is listed here as public on purpose.

Adding a URL fails this test until it is either protected or added to PUBLIC with a reason, and to the
route table in docs/routes.md.
"""
from django.conf import settings
from django.core.cache import cache
from django.test import TestCase
from django.urls import URLPattern, URLResolver, get_resolver

from accounts.forms import LengthLimited

PUBLIC = {
    # Public site, paid audit and webhooks (core/urls.py; tested in core/tests).
    "landing", "marketing_page", "free_check", "check_result", "contact", "legal", "audit_order", "audit_pay",
    "audit_callback", "audit_report", "razorpay_webhook", "robots_txt", "healthz",
    "readyz", "client_errors", "call_page", "cal_webhook",
    # Signing in, up and out, and the code steps that follow (they need a pending sign-in in the session).
    "account_login", "account_signup", "account_logout", "account_inactive",
    "account_reset_password", "account_confirm_password_reset_code", "account_complete_password_reset",
    "account_password_reset_completed", "account_request_login_code", "account_confirm_login_code",
    "account_email_verification_sent", "mfa_authenticate",
}


def named_patterns(patterns=None, prefix="", with_callback=False):
    for p in patterns if patterns is not None else get_resolver().url_patterns:
        if isinstance(p, URLResolver):
            yield from named_patterns(p.url_patterns, prefix + str(p.pattern), with_callback)
        elif isinstance(p, URLPattern):
            yield (p.name, prefix + str(p.pattern), p.callback) if with_callback else (p.name, prefix + str(p.pattern))


class RouteAuthTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_sign_in_is_required_by_default(self):
        """Deny by default: Django's LoginRequiredMiddleware protects every view not marked login_not_required."""
        middleware = settings.MIDDLEWARE
        self.assertIn("django.contrib.auth.middleware.LoginRequiredMiddleware", middleware)
        self.assertGreater(middleware.index("django.contrib.auth.middleware.LoginRequiredMiddleware"),
                           middleware.index("django.contrib.auth.middleware.AuthenticationMiddleware"))

    def test_only_the_listed_views_opt_out_of_sign_in(self):
        """Covers parameterised routes too: a view is public exactly when it is listed in PUBLIC."""
        for name, route, callback in named_patterns(with_callback=True):
            public = not getattr(callback, "login_required", True)
            self.assertEqual(public, name in PUBLIC, f"{name} ({route}): public={public}; update PUBLIC or the view")

    def test_every_private_url_redirects_anonymous_visitors_to_sign_in(self):
        private = [(name, route) for name, route in named_patterns() if name not in PUBLIC]
        self.assertTrue(private)
        for name, route in private:
            self.assertNotIn("<", route, f"{name}: add a test for this parameterised private route")
            for method in (self.client.get, self.client.post):
                response = method("/" + route.lstrip("^").rstrip("$"), secure=True)
                self.assertEqual(response.status_code, 302, f"{method.__name__.upper()} {name}")
                self.assertTrue(response["Location"].startswith("/account/login/"), f"{name} -> {response['Location']}")

    def test_route_table_lists_every_route(self):
        table = (settings.BASE_DIR / "docs" / "routes.md").read_text(encoding="utf-8")
        missing = sorted({name for name, _ in named_patterns() if f"`{name}`" not in table})
        self.assertEqual(missing, [], "add these routes to docs/routes.md")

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
