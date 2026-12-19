"""
TopNotchListing settings.

Secure by default: APP_ENV defaults to "production" (rule 10). Set APP_ENV=development only on
your own computer. In production the app refuses to start without its secrets (see REQUIRED below).
"""
import os

from csp.constants import NONE, SELF, UNSAFE_INLINE
from django.core.exceptions import ImproperlyConfigured

from .env import BASE_DIR, database_from_url, env_list, load_dotenv

load_dotenv()

APP_ENV = os.getenv("APP_ENV", "production").strip().lower()
IS_PRODUCTION = APP_ENV == "production"
DEBUG = APP_ENV == "development"

# ------------------------------------------------------------------ secrets and hosts
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")
if not SECRET_KEY and not IS_PRODUCTION:
    SECRET_KEY = "dev-only-insecure-key-never-used-in-production-" + APP_ENV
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
    "core",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "topnotch.middleware.SecurityHeadersMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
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

# Same policy as the FastAPI app: no inline scripts, no third-party scripts except Turnstile.
CONTENT_SECURITY_POLICY = {
    "DIRECTIVES": {
        "default-src": [SELF],
        "script-src": [SELF, "https://challenges.cloudflare.com"],
        "style-src": [SELF, UNSAFE_INLINE, "https://fonts.googleapis.com"],
        "font-src": [SELF, "https://fonts.gstatic.com"],
        "img-src": [SELF, "data:"],
        "connect-src": [SELF],
        "frame-src": ["https://challenges.cloudflare.com"],
        "frame-ancestors": [NONE],
        "base-uri": [SELF],
        "form-action": [SELF],
        "object-src": [NONE],
    },
}

# ------------------------------------------------------------------ static files
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "app" / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# ------------------------------------------------------------------ i18n
LANGUAGE_CODE = "en-gb"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

# ------------------------------------------------------------------ logging: never send stack traces to users
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}

# ------------------------------------------------------------------ business settings
AGENCY_NAME = os.getenv("AGENCY_NAME", "Your Agency")
AGENCY_EMAIL = os.getenv("AGENCY_EMAIL", "hello@youragency.com")
TURNSTILE_SITE_KEY = os.getenv("TURNSTILE_SITE_KEY", "")
TURNSTILE_SECRET_KEY = os.getenv("TURNSTILE_SECRET_KEY", "")
CAL_BOOKING_URL = os.getenv("CAL_BOOKING_URL", "").strip().rstrip("/")

# Payments: Razorpay hosted Payment Links (no card data touches this server).
RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID", "").strip()
RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET", "").strip()
RAZORPAY_WEBHOOK_SECRET = os.getenv("RAZORPAY_WEBHOOK_SECRET", "").strip()

# Claude writes the paid audit's fix plan.
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
AUDIT_REPORT_MODEL = os.getenv("AUDIT_REPORT_MODEL", "claude-haiku-5-5").strip()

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
        "RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET (paid audit checkout)": bool(RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET),
        "RAZORPAY_WEBHOOK_SECRET (verifies payment webhooks)": bool(RAZORPAY_WEBHOOK_SECRET),
        "ANTHROPIC_API_KEY (paid audit fix plan)": bool(ANTHROPIC_API_KEY),
    }
    missing = [name for name, ok in REQUIRED.items() if not ok]
    if missing:
        raise ImproperlyConfigured("Production settings missing: " + "; ".join(missing))
