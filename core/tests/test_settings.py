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
