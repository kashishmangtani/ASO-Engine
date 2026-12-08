"""Shared test setup: run the app in strict PRODUCTION mode with a throwaway database.

Settings are read when the app is imported, so this must run before any test module imports it.
"""
import os
import tempfile

_tmp = tempfile.mkdtemp()
os.environ.update({
    "APP_ENV": "production",
    "ADMIN_USER": "admin",
    "ADMIN_PASSWORD": "correct-horse-battery-staple",
    "TURNSTILE_SITE_KEY": "test-site-key",
    "TURNSTILE_SECRET_KEY": "test-secret-key",
    "ALLOWED_HOSTS": "testserver",
    "DEMO_MODE": "0",
    "DB_PATH": os.path.join(_tmp, "test.db"),
    "PUBLIC_URL": "https://testserver",
})
os.environ.pop("ANTHROPIC_API_KEY", None)
os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)
