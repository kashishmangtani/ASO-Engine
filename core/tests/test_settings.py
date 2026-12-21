import os
import subprocess
import sys

from django.conf import settings
from django.test import SimpleTestCase


class ProductionSettingsTests(SimpleTestCase):
    def test_debug_off_and_secure_defaults(self):
        self.assertFalse(settings.DEBUG)
        self.assertTrue(settings.SECURE_SSL_REDIRECT)
        self.assertTrue(settings.SESSION_COOKIE_SECURE and settings.CSRF_COOKIE_SECURE)
        from topnotch import settings as base   # the test module swaps in a fast hasher
        self.assertEqual(base.PASSWORD_HASHERS[0], "django.contrib.auth.hashers.Argon2PasswordHasher")
        self.assertNotIn("django.contrib.admindocs", settings.INSTALLED_APPS)

    def test_production_refuses_to_start_without_secrets(self):
        env = {k: v for k, v in os.environ.items()
               if k not in {"DJANGO_SECRET_KEY", "DATABASE_URL", "REDIS_URL", "TURNSTILE_SITE_KEY",
                            "TURNSTILE_SECRET_KEY", "ALLOWED_HOSTS", "APP_ENV", "DJANGO_SETTINGS_MODULE"}}
        env["DJANGO_SETTINGS_MODULE"] = "topnotch.settings"
        r = subprocess.run([sys.executable, "-c", "import django; django.setup()"],
                           env=env, capture_output=True, text=True, cwd=settings.BASE_DIR)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Production settings missing", r.stderr)
        self.assertIn("DJANGO_SECRET_KEY", r.stderr)

    def test_production_needs_email_settings_and_secure_session_cookies(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("EMAIL_", "DEFAULT_FROM_EMAIL"))}
        env.update(APP_ENV="production", DJANGO_SETTINGS_MODULE="topnotch.settings",
                   DJANGO_SECRET_KEY="k" * 60, ALLOWED_HOSTS="example.com", DATABASE_URL="postgres://u:p@h/d",
                   REDIS_URL="redis://h/0", TURNSTILE_SITE_KEY="s", TURNSTILE_SECRET_KEY="s",
                   RAZORPAY_KEY_ID="k", RAZORPAY_KEY_SECRET="k", RAZORPAY_WEBHOOK_SECRET="k", ANTHROPIC_API_KEY="k")
        r = subprocess.run([sys.executable, "-c", "import django; django.setup()"],
                           env=env, capture_output=True, text=True, cwd=settings.BASE_DIR)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("EMAIL_HOST", r.stderr)
        self.assertTrue(settings.SESSION_COOKIE_SECURE and settings.SESSION_COOKIE_HTTPONLY)
        self.assertTrue(settings.SESSION_COOKIE_NAME.startswith("__Host-"))
        self.assertEqual(settings.AUTHENTICATION_BACKENDS, ["allauth.account.auth_backends.AuthenticationBackend"])
