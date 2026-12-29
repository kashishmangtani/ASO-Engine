"""
Test settings: the real production configuration, with throwaway secrets.

Tests therefore prove production behaviour (HTTPS redirect, secure cookies, CAPTCHA required).
Postgres comes from TEST_DATABASE_URL (CI runs a Postgres service).
"""
import os

os.environ["APP_ENV"] = "production"
os.environ.setdefault("DJANGO_SECRET_KEY", "test-" + "x" * 60)
os.environ.setdefault("ALLOWED_HOSTS", "testserver,www.example.com")
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "postgres://postgres:postgres@localhost:5432/topnotch")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/9")
os.environ.setdefault("TURNSTILE_SITE_KEY", "test-site-key")
os.environ.setdefault("TURNSTILE_SECRET_KEY", "test-secret-key")
os.environ.setdefault("RAZORPAY_KEY_ID", "rzp_test_key")
os.environ.setdefault("RAZORPAY_KEY_SECRET", "test-razorpay-key-secret")
os.environ.setdefault("RAZORPAY_WEBHOOK_SECRET", "test-razorpay-webhook-secret")
os.environ.setdefault("ANTHROPIC_API_KEY", "test-anthropic-key")
os.environ.setdefault("EMAIL_HOST", "smtp.example.com")
os.environ.setdefault("EMAIL_HOST_USER", "test-smtp-user")
os.environ.setdefault("EMAIL_HOST_PASSWORD", "test-smtp-password")
os.environ.setdefault("DEFAULT_FROM_EMAIL", "Test Agency <hello@example.com>")
os.environ.setdefault("ALERT_EMAILS", "alerts@example.com")

from .settings import *  # noqa: E402,F401,F403

# One process, no Redis needed in tests.
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
SILENCED_SYSTEM_CHECKS = ["django_ratelimit.E003", "django_ratelimit.W001"]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # speed only; production uses Argon2

# Test set-up code creates data for many organisations directly, so new connections start with
# row-level security bypassed. Every request through the test client still runs under the policies
# (RowLevelSecurityMiddleware), and accounts/tests/test_rls.py tests the policies themselves.
# The database role must not be a superuser, or Postgres skips the policies (test_rls checks this).
RLS_TEST_SYSTEM_DEFAULT = True

# Background jobs run immediately, in the test process (no worker, no Redis). Tests that check the queue itself
# patch the enqueue call (core/tests/test_report_queue.py).
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
