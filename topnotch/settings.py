"""
TopNotchListing settings.

Secure by default: APP_ENV defaults to "production" (rule 10). Set APP_ENV=development only on
your own computer. In production the app refuses to start without its secrets (see REQUIRED below).
"""
import os
import re

from celery.schedules import crontab
from csp.constants import NONE, SELF
from django.core.exceptions import ImproperlyConfigured

from .env import BASE_DIR, database_from_url, env_list, load_dotenv

load_dotenv()

APP_ENV = os.getenv("APP_ENV", "production").strip().lower()
IS_PRODUCTION = APP_ENV == "production"
# Which copy of the production stack this is. Staging runs APP_ENV=production (same security settings) plus
# SITE_ENVIRONMENT=staging: a banner on every page, noindex everywhere, and an email allow-list (topnotch/mail.py).
SITE_ENVIRONMENT = os.getenv("SITE_ENVIRONMENT", "production").strip().lower()
if SITE_ENVIRONMENT not in {"production", "staging"}:
    raise ImproperlyConfigured("SITE_ENVIRONMENT must be production or staging")
IS_STAGING = SITE_ENVIRONMENT == "staging"
DEBUG = APP_ENV == "development"

# ------------------------------------------------------------------ secrets and hosts
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")
if not SECRET_KEY and not IS_PRODUCTION:
    SECRET_KEY = "dev-only-insecure-key-never-used-in-production-" + APP_ENV
# While rotating the key, list the old one here (comma-separated) so 2FA secrets and sessions keep working.
SECRET_KEY_FALLBACKS = env_list("DJANGO_SECRET_KEY_FALLBACKS")
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS") or (["localhost", "127.0.0.1", "testserver"] if not IS_PRODUCTION else [])
CSRF_TRUSTED_ORIGINS = [f"https://{h}" for h in ALLOWED_HOSTS if h not in {"localhost", "127.0.0.1", "testserver"}]

# ------------------------------------------------------------------ apps
INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "csp",
    "allauth",
    "allauth.account",
    "allauth.mfa",
    "accounts",
    "core",
    "billing",
]

MIDDLEWARE = [
    "topnotch.observability.RequestLogMiddleware",   # first: every request gets an ID and one log line
    "django.middleware.security.SecurityMiddleware",
    "topnotch.middleware.SecurityHeadersMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.auth.middleware.LoginRequiredMiddleware",  # rule 2: deny by default; public views opt out
    "accounts.rls.RowLevelSecurityMiddleware",       # rule 1: Postgres sees only this user's organisations
    "allauth.account.middleware.AccountMiddleware",
    "accounts.middleware.AccountSecurityMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "csp.middleware.CSPMiddleware",
]

ROOT_URLCONF = "topnotch.urls"
WSGI_APPLICATION = "topnotch.wsgi.application"
ASGI_APPLICATION = "topnotch.asgi.application"

TEMPLATES = [
    {   # Public site and customer pages: Jinja2, autoescape on (rule 5).
        "BACKEND": "django.template.backends.jinja2.Jinja2",
        "DIRS": [BASE_DIR / "templates" / "jinja2"],
        "APP_DIRS": False,
        "OPTIONS": {"environment": "topnotch.jinja2.environment", "autoescape": True},
    },
    {   # Django's own templates (admin, auth emails) when those apps are added.
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": [
            "django.template.context_processors.request",
            "django.contrib.auth.context_processors.auth",
            "django.contrib.messages.context_processors.messages",
        ]},
    },
]

# ------------------------------------------------------------------ database
DATABASE_URL = os.getenv("DATABASE_URL", "")
if DATABASE_URL:
    DATABASES = {"default": database_from_url(DATABASE_URL)}
else:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "data" / "dev.sqlite3"}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ------------------------------------------------------------------ cache (rate limits need a shared cache)
REDIS_URL = os.getenv("REDIS_URL", "")
CACHES = {"default": (
    {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}
    if REDIS_URL else {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
)}
if not REDIS_URL:
    # Local memory is fine on one dev machine; production requires Redis (checked below).
    SILENCED_SYSTEM_CHECKS = ["django_ratelimit.E003", "django_ratelimit.W001"]

# ------------------------------------------------------------------ accounts (django-allauth, doc 12 §6)
AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["allauth.account.auth_backends.AuthenticationBackend"]
LOGIN_URL = "account_login"
LOGIN_REDIRECT_URL = "/app/"

ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*"]
ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_USER_MODEL_EMAIL_FIELD = "email"
ACCOUNT_UNIQUE_EMAIL = True
ACCOUNT_PREVENT_ENUMERATION = True          # never reveal whether an email has an account
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
ACCOUNT_EMAIL_VERIFICATION_BY_CODE_ENABLED = True
ACCOUNT_LOGIN_BY_CODE_ENABLED = True        # the "magic link": a one-time code by email
ACCOUNT_LOGIN_BY_CODE_TIMEOUT = 15 * 60     # doc 12: 15-minute single-use
ACCOUNT_PASSWORD_RESET_BY_CODE_ENABLED = True
# Emailed codes: set explicitly (not left to allauth defaults) and tested in accounts/tests/test_email_codes.py.
ACCOUNT_EMAIL_VERIFICATION_BY_CODE_TIMEOUT = 15 * 60
ACCOUNT_EMAIL_VERIFICATION_BY_CODE_MAX_ATTEMPTS = 3
ACCOUNT_PASSWORD_RESET_BY_CODE_TIMEOUT = 15 * 60
ACCOUNT_PASSWORD_RESET_BY_CODE_MAX_ATTEMPTS = 3
ACCOUNT_LOGIN_BY_CODE_MAX_ATTEMPTS = 3
ACCOUNT_CHANGE_EMAIL = True
ACCOUNT_MAX_EMAIL_ADDRESSES = 2             # the current address plus one being verified
ACCOUNT_EMAIL_NOTIFICATIONS = True          # tell people when their password, email or 2FA changes
ACCOUNT_LOGOUT_ON_GET = False               # signing out is a POST with CSRF
ACCOUNT_LOGOUT_REDIRECT_URL = "/"
ACCOUNT_SIGNUP_REDIRECT_URL = "/app/"
ACCOUNT_SESSION_REMEMBER = True
ACCOUNT_REAUTHENTICATION_TIMEOUT = 10 * 60
ACCOUNT_EMAIL_SUBJECT_PREFIX = ""
ACCOUNT_RATE_LIMITS = {                     # rule 4 (stored in the shared Redis cache in production)
    "login": "30/m/ip",
    "login_failed": "10/m/ip,5/300s/key",
    "signup": "10/h/ip",
    "reset_password": "10/h/ip,3/h/key",
    "request_login_code": "10/h/ip,3/15m/key",
    "confirm_email": "1/10s/key",
}
ACCOUNT_FORMS = {name: f"accounts.forms.{cls}" for name, cls in {
    "signup": "SignupForm", "login": "LoginForm",
    "request_login_code": "RequestLoginCodeForm", "confirm_login_code": "ConfirmLoginCodeForm",
    "confirm_email_verification_code": "ConfirmEmailVerificationCodeForm",
    "reset_password": "ResetPasswordForm", "confirm_password_reset_code": "ConfirmPasswordResetCodeForm",
    "reset_password_from_key": "ResetPasswordKeyForm", "change_password": "ChangePasswordForm",
    "set_password": "SetPasswordForm", "add_email": "AddEmailForm", "change_email": "ChangeEmailForm",
    "reauthenticate": "ReauthenticateForm",
    "confirm_reauthentication_code": "ConfirmReauthenticationCodeForm", "user_token": "UserTokenForm",
}.items()}

MFA_ADAPTER = "accounts.adapters.MFAAdapter"     # secrets encrypted at rest; staff keep 2FA
MFA_SUPPORTED_TYPES = ["totp", "recovery_codes"]
MFA_RECOVERY_CODE_COUNT = 10
MFA_PASSKEY_LOGIN_ENABLED = False
MFA_TRUST_ENABLED = False                   # always ask for the code; no "trust this browser"
MFA_FORMS = {name: f"accounts.forms.{cls}" for name, cls in {
    "authenticate": "MFAAuthenticateForm", "reauthenticate": "MFAReauthenticateForm",
    "activate_totp": "ActivateTOTPForm", "deactivate_totp": "DeactivateTOTPForm",
    "generate_recovery_codes": "GenerateRecoveryCodesForm",
}.items()}

# Server-side sessions (revocable). Customers: 30 days, extended while active; staff: 12 hours
# (accounts.middleware). The session id is rotated at sign-in by Django.
SESSION_COOKIE_AGE = 30 * 24 * 60 * 60
SESSION_COOKIE_NAME = "__Host-sessionid" if IS_PRODUCTION else "sessionid"
CSRF_COOKIE_NAME = "__Host-csrftoken" if IS_PRODUCTION else "csrftoken"

# ------------------------------------------------------------------ passwords (Argon2 first)
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ------------------------------------------------------------------ HTTPS and security headers (rules 9, 18)
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = IS_PRODUCTION
SECURE_HSTS_SECONDS = 63072000 if IS_PRODUCTION else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = IS_PRODUCTION
SECURE_HSTS_PRELOAD = IS_PRODUCTION
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SESSION_COOKIE_SECURE = IS_PRODUCTION
CSRF_COOKIE_SECURE = IS_PRODUCTION
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True

# Page views and Core Web Vitals (item 36): Cloudflare Web Analytics, cookieless. The site token is public (it is
# in every page). Empty means off; when set, the CSP allows exactly Cloudflare's beacon script and its endpoint.
CLOUDFLARE_WEB_ANALYTICS_TOKEN = os.getenv("CLOUDFLARE_WEB_ANALYTICS_TOKEN", "").strip()
if CLOUDFLARE_WEB_ANALYTICS_TOKEN and not re.fullmatch(r"[0-9a-f]{32}", CLOUDFLARE_WEB_ANALYTICS_TOKEN):
    raise ImproperlyConfigured("CLOUDFLARE_WEB_ANALYTICS_TOKEN must be the 32-character token Cloudflare shows")
CF_ANALYTICS_SCRIPT = "https://static.cloudflareinsights.com"
CF_ANALYTICS_ENDPOINT = "https://cloudflareinsights.com"

# No inline scripts; third-party scripts only from Turnstile (and Cloudflare's analytics beacon when it's on).
CONTENT_SECURITY_POLICY = {
    "DIRECTIVES": {
        "default-src": [SELF],
        "script-src": [SELF, "https://challenges.cloudflare.com",
                       *([CF_ANALYTICS_SCRIPT] if CLOUDFLARE_WEB_ANALYTICS_TOKEN else [])],
        "style-src": [SELF, "https://fonts.googleapis.com"],
        "font-src": [SELF, "https://fonts.gstatic.com"],
        "img-src": [SELF, "data:"],
        "connect-src": [SELF, *([CF_ANALYTICS_ENDPOINT] if CLOUDFLARE_WEB_ANALYTICS_TOKEN else [])],
        "frame-src": ["https://challenges.cloudflare.com"],
        "frame-ancestors": [NONE],
        "base-uri": [SELF],
        "form-action": [SELF],
        "object-src": [NONE],
    },
}

# ------------------------------------------------------------------ static files
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# ------------------------------------------------------------------ i18n
LANGUAGE_CODE = "en-gb"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

# ------------------------------------------------------------------ logging and alerts
# Never send stack traces to users (rule 10). Errors are emailed to ALERT_EMAILS instead: server
# errors, failed or mismatched payments, refused AI calls, bad webhook signatures. topnotch.alerts
# sends at most ALERTS_PER_HOUR emails for the same problem and never includes form data.
ADMINS = [("Alerts", e) for e in env_list("ALERT_EMAILS")]
try:
    ALERTS_PER_HOUR = int(os.getenv("ALERTS_PER_HOUR", "3"))
except ValueError:
    raise ImproperlyConfigured("ALERTS_PER_HOUR must be a whole number, e.g. 3") from None
# Logs (production readiness item 31): JSON lines in production and staging, readable text on your computer.
# Every line carries the request ID; secrets and emails are blanked before writing (topnotch/observability.py).
LOG_FORMAT = os.getenv("LOG_FORMAT", "json" if IS_PRODUCTION else "text").strip().lower()
if LOG_FORMAT not in {"json", "text"}:
    raise ImproperlyConfigured("LOG_FORMAT must be json or text")
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "context": {"()": "topnotch.observability.ContextFilter"},
        "scrub": {"()": "topnotch.observability.ScrubFilter"},
    },
    "formatters": {
        "json": {"()": "topnotch.observability.JsonFormatter", "fmt": "%(asctime)s %(levelname)s %(name)s "
                 "%(message)s %(request_id)s %(user_id)s",
                 "rename_fields": {"asctime": "time", "levelname": "level", "name": "logger"}},
        "text": {"()": "topnotch.observability.TextFormatter",
                 "format": "%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": LOG_FORMAT, "filters": ["context", "scrub"]},
        "alerts": {"class": "topnotch.alerts.ThrottledAlertHandler", "level": "ERROR",
                   "filters": ["context", "scrub"]},
    },
    "root": {"handlers": ["console", "alerts"], "level": "INFO"},
    # Replace Django's own error emailer (AdminEmailHandler): it would send full request reports, unthrottled,
    # once ADMINS is set. Django's messages still reach the console and the alert handler through the root logger.
    "loggers": {"django": {"handlers": [], "level": "INFO", "propagate": True}},
}

# Error tracking (item 32): Sentry, only when SENTRY_DSN is set. Sends no personal data (topnotch/sentry.py).
# RELEASE is the commit the image was built from (deploy/Dockerfile), so each error names the release.
SENTRY_DSN = os.getenv("SENTRY_DSN", "").strip()
RELEASE = os.getenv("RELEASE", "").strip()
from .sentry import init as _init_sentry  # noqa: E402 (needs the values above)

SENTRY_ENABLED = _init_sentry(SENTRY_DSN, SITE_ENVIRONMENT, RELEASE)

# ------------------------------------------------------------------ business settings
AGENCY_NAME = os.getenv("AGENCY_NAME", "Your Agency")
AGENCY_EMAIL = os.getenv("AGENCY_EMAIL", "hello@youragency.com")
MFA_TOTP_ISSUER = AGENCY_NAME
TURNSTILE_SITE_KEY = os.getenv("TURNSTILE_SITE_KEY", "")
TURNSTILE_SECRET_KEY = os.getenv("TURNSTILE_SECRET_KEY", "")
# Free discovery call (core/views_calls.py). The booking page is a Cal.com event link; bookings come back through
# the signed webhook at /webhooks/cal (rule 19). Without the secret the webhook refuses everything.
CAL_BOOKING_URL = os.getenv("CAL_BOOKING_URL", "").strip().rstrip("/")
if CAL_BOOKING_URL and not re.fullmatch(r"https://cal\.com/[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)?", CAL_BOOKING_URL):
    raise ImproperlyConfigured("CAL_BOOKING_URL must be a Cal.com event link, e.g. https://cal.com/name/discovery-call")
CAL_WEBHOOK_SECRET = os.getenv("CAL_WEBHOOK_SECRET", "").strip()
DISCOVERY_CALL_MINUTES = 20

# Email (sign-up codes, sign-in codes, password reset). Any SMTP provider: Resend or Postmark (doc 12).
EMAIL_HOST = os.getenv("EMAIL_HOST", "").strip()
try:
    EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
except ValueError:
    raise ImproperlyConfigured("EMAIL_PORT must be a number, e.g. 587") from None
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "").strip()
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "").strip()
EMAIL_USE_SSL = EMAIL_PORT == 465
EMAIL_USE_TLS = not EMAIL_USE_SSL           # never send credentials or codes unencrypted (rule 9)
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "").strip() or f"{AGENCY_NAME} <{AGENCY_EMAIL}>"
SERVER_EMAIL = DEFAULT_FROM_EMAIL
EMAIL_BACKEND = ("django.core.mail.backends.smtp.EmailBackend" if EMAIL_HOST
                 else "django.core.mail.backends.console.EmailBackend")  # local: emails print to the console
# Staging: only addresses or "@domains" on this list receive email; everything else is dropped (topnotch/mail.py).
STAGING_EMAIL_ALLOWLIST = [a.lower() for a in env_list("STAGING_EMAIL_ALLOWLIST")]
if IS_STAGING:
    STAGING_REAL_EMAIL_BACKEND, EMAIL_BACKEND = EMAIL_BACKEND, "topnotch.mail.StagingAllowListBackend"

# Payments: Razorpay hosted Payment Links (no card data touches this server).
# PAYMENTS_ENABLED=false runs the site with online payment off (e.g. before Razorpay KYC is approved): plans and
# audits are booked through the contact form, checkout pages send visitors there, and Razorpay keys aren't needed.
PAYMENTS_ENABLED = os.getenv("PAYMENTS_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}
RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID", "").strip()
RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET", "").strip()
RAZORPAY_WEBHOOK_SECRET = os.getenv("RAZORPAY_WEBHOOK_SECRET", "").strip()

# Claude writes the paid audit's fix plan.
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
AUDIT_REPORT_MODEL = os.getenv("AUDIT_REPORT_MODEL", "claude-haiku-5-5").strip()
# Used only when the primary model is down or its circuit breaker is open (core/ai_breaker.py). Empty = none.
AUDIT_REPORT_FALLBACK_MODEL = os.getenv("AUDIT_REPORT_FALLBACK_MODEL", "claude-sonnet-5-5").strip()

# AI spending guard (core.ai_budget). Prices: US dollars per million tokens (input, output), from
# Anthropic's price list, Dec 2026. Claude Haiku 5.5 costs more above 100K-token prompts; ours are far smaller.
# A model missing here is refused, so add its price before switching to it.
AI_MODEL_PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}
# Background jobs (Celery, topnotch/celery.py). The queue is Redis. Without REDIS_URL (local development only)
# jobs run immediately in the web process, so the site still works on a laptop.
# Vercel (VERCEL=1, set by Vercel itself) has no always-on worker, so there too jobs run inside the request,
# and the scheduled jobs below do not run (docs/18-deployment.md, "Vercel").
ON_VERCEL = os.getenv("VERCEL", "") == "1"
CELERY_BROKER_URL = REDIS_URL
CELERY_TASK_ALWAYS_EAGER = not REDIS_URL or ON_VERCEL
JOBS_NEED_WORKER = bool(REDIS_URL) and not ON_VERCEL     # /readyz checks the worker's heartbeat only then
CELERY_TASK_IGNORE_RESULT = True
CELERY_TASK_ACKS_LATE = True                 # a job a crashed worker was running is picked up again
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_SOFT_TIME_LIMIT = 540            # seconds; the report job finishes well within this
CELERY_TASK_TIME_LIMIT = 600
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_BROKER_TRANSPORT_OPTIONS = {"visibility_timeout": 3600}
# Scheduled jobs, run by the worker's embedded beat (docker-compose.yml): no cron entry on the server.
# Backups and the restore drill run in the scheduler service instead (deploy/backup/schedule.sh).
CELERY_TIMEZONE = "UTC"
CELERY_BEAT_SCHEDULE = {
    "nightly-data-clean-up": {"task": "core.tasks.purge_old_data", "schedule": crontab(hour=3, minute=15)},
    "worker-heartbeat": {"task": "core.tasks.worker_heartbeat", "schedule": 60.0},   # read by /readyz
    "health-watch": {"task": "core.tasks.health_watch", "schedule": 300.0},   # alerts (core/watch.py)
}
# Public address used in emails (the first allowed host).
SITE_URL = f"https://{ALLOWED_HOSTS[0]}" if IS_PRODUCTION and ALLOWED_HOSTS else "http://localhost:8000"

AI_KILL_SWITCH = os.getenv("AI_KILL_SWITCH", "false").strip().lower() in {"1", "true", "yes", "on"}


def _dollars(name: str, default: str) -> float:
    try:
        value = float(os.getenv(name, default))
    except ValueError:
        raise ImproperlyConfigured(f"{name} must be a number of US dollars, e.g. {default}") from None
    if value <= 0:
        raise ImproperlyConfigured(f"{name} must be more than 0 (use AI_KILL_SWITCH=true to stop AI calls)")
    return value


AI_DAILY_BUDGET_USD = _dollars("AI_DAILY_BUDGET_USD", "25")
AI_DAILY_BUDGET_PER_ORG_USD = _dollars("AI_DAILY_BUDGET_PER_ORG_USD", "3")
# Monthly AI spend per organisation, by its live plan (production readiness item 18). "none" = no live plan.
# Paid one-off reports (AI_PLAN_EXEMPT_PURPOSES) don't count: each is already paid for.
AI_MONTHLY_BUDGET_BY_PLAN_USD = {
    "none": _dollars("AI_MONTHLY_BUDGET_NO_PLAN_USD", "1"),
    "starter": _dollars("AI_MONTHLY_BUDGET_STARTER_USD", "2"),
    "pro": _dollars("AI_MONTHLY_BUDGET_PRO_USD", "5"),
    "enterprise": _dollars("AI_MONTHLY_BUDGET_ENTERPRISE_USD", "20"),
}
AI_PLAN_EXEMPT_PURPOSES = {"paid_audit_report"}

# Data retention (manage.py purge_old_data, run nightly). India's CERT-In directions require security
# logs to be kept for at least 180 days, so the audit log can't be set lower than that.
RETENTION_DAYS = {
    "leads": int(os.getenv("RETENTION_LEADS_DAYS", "365")),
    "unpaid_orders": int(os.getenv("RETENTION_UNPAID_ORDERS_DAYS", "90")),
    "audit_log": max(180, int(os.getenv("RETENTION_AUDIT_LOG_DAYS", "365"))),
    "webhook_events": int(os.getenv("RETENTION_WEBHOOK_EVENTS_DAYS", "400")),
    "ai_spend": int(os.getenv("RETENTION_AI_SPEND_DAYS", "800")),
    "discovery_calls": int(os.getenv("RETENTION_DISCOVERY_CALLS_DAYS", "365")),
}

# Tests only (topnotch/settings_test.py): new database connections start with row-level security
# bypassed, so test set-up can create any organisation's data; requests still run under the policies.
RLS_TEST_SYSTEM_DEFAULT = False

# GST: not registered yet, so off. When switched on it is added to INR prices at checkout.
GST_ENABLED = os.getenv("GST_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
try:
    GST_RATE_PERCENT = int(os.getenv("GST_RATE_PERCENT", "18"))
except ValueError:
    raise ImproperlyConfigured("GST_RATE_PERCENT must be a whole number, e.g. 18") from None
if not 0 <= GST_RATE_PERCENT <= 100:
    raise ImproperlyConfigured("GST_RATE_PERCENT must be between 0 and 100")

# ------------------------------------------------------------------ refuse to start insecurely (rule 10)
if IS_PRODUCTION:
    REQUIRED = {
        "DJANGO_SECRET_KEY (50+ random characters)": len(SECRET_KEY) >= 50,
        "ALLOWED_HOSTS": bool(ALLOWED_HOSTS),
        "DATABASE_URL (postgres://...)": bool(DATABASE_URL),
        "REDIS_URL (shared rate limits and background jobs)": bool(REDIS_URL),
        "TURNSTILE_SITE_KEY and TURNSTILE_SECRET_KEY (CAPTCHA on public forms)": bool(TURNSTILE_SITE_KEY and TURNSTILE_SECRET_KEY),
        # Razorpay and Anthropic are needed only while online payment is on (PAYMENTS_ENABLED).
        "RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET (paid audit checkout), or PAYMENTS_ENABLED=false":
            not PAYMENTS_ENABLED or bool(RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET),
        "RAZORPAY_WEBHOOK_SECRET (verifies payment webhooks), or PAYMENTS_ENABLED=false":
            not PAYMENTS_ENABLED or bool(RAZORPAY_WEBHOOK_SECRET),
        "ANTHROPIC_API_KEY (paid audit fix plan), or PAYMENTS_ENABLED=false":
            not PAYMENTS_ENABLED or bool(ANTHROPIC_API_KEY),
        "EMAIL_HOST, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD and DEFAULT_FROM_EMAIL (account emails)":
            bool(EMAIL_HOST and EMAIL_HOST_USER and EMAIL_HOST_PASSWORD and os.getenv("DEFAULT_FROM_EMAIL", "").strip()),
        "ALERT_EMAILS (where error and security alerts go)": bool(ADMINS),
    }
    missing = [name for name, ok in REQUIRED.items() if not ok]
    if missing:
        raise ImproperlyConfigured("Production settings missing: " + "; ".join(missing))
