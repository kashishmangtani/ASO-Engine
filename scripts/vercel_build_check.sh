#!/usr/bin/env bash
# CI: run vercel_build.sh the way Vercel does (from its own folder, as ./name) against a real Postgres with
# the two row-level-security roles, then check the results. Every value here is a throwaway for this run.
set -euo pipefail
cd "$(dirname "$0")/.."
db() { psql -h localhost -U postgres -v ON_ERROR_STOP=1 -tA "$@"; }

db -c "CREATE ROLE topnotch_owner LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE PASSWORD 'ci_owner'" \
   -c "CREATE ROLE topnotch_app LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE PASSWORD 'ci_app'" \
   -c "CREATE DATABASE vercel_ci"
# The same grants the owner runs in Neon (docs/18-deployment.md, "Vercel").
db -d vercel_ci -c "GRANT CONNECT, TEMPORARY ON DATABASE vercel_ci TO topnotch_owner, topnotch_app" \
   -c "GRANT USAGE, CREATE ON SCHEMA public TO topnotch_owner" \
   -c "GRANT USAGE ON SCHEMA public TO topnotch_app"

export VERCEL=1 VERCEL_ENV=production APP_ENV=production
export DATABASE_URL="postgresql://topnotch_app:ci_app@localhost:5432/vercel_ci"
export MIGRATION_DATABASE_URL="postgresql://topnotch_owner:ci_owner@localhost:5432/vercel_ci"
export REDIS_URL="redis://localhost:6379/0" ALLOWED_HOSTS="site.test" PAYMENTS_ENABLED=false
DJANGO_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(64))')"; export DJANGO_SECRET_KEY
export TURNSTILE_SITE_KEY=ci TURNSTILE_SECRET_KEY=ci ANTHROPIC_API_KEY=ci
export EMAIL_HOST=smtp.site.test EMAIL_HOST_USER=ci EMAIL_HOST_PASSWORD=ci
export DEFAULT_FROM_EMAIL=ci@site.test ALERT_EMAILS=ci@site.test

./vercel_build.sh
./vercel_build.sh     # every deploy runs it again on the same database

test -f vercel_static/static/site/pages.css || { echo "styles are not where /static/ looks" >&2; exit 1; }
owner="$(db -d vercel_ci -c "SELECT tableowner FROM pg_tables WHERE tablename = 'accounts_user'")"
[ "$owner" = topnotch_owner ] || { echo "accounts_user is owned by '$owner'" >&2; exit 1; }

# The function starts with the same settings, and the site's own role can read its tables.
python - <<'PY'
import io
from api.index import app
from django.contrib.auth import get_user_model

seen = []
body = b"".join(app({
    "REQUEST_METHOD": "GET", "PATH_INFO": "/healthz", "SERVER_NAME": "site.test", "SERVER_PORT": "443",
    "HTTP_HOST": "site.test", "HTTP_X_FORWARDED_PROTO": "https", "HTTP_X_REAL_IP": "203.0.113.7",
    "SERVER_PROTOCOL": "HTTP/1.1", "wsgi.url_scheme": "https", "wsgi.input": io.BytesIO(),
    "wsgi.errors": io.StringIO(),
}, lambda status, headers: seen.append(status)))
assert seen[0].startswith("200"), (seen, body[:200])
assert get_user_model().objects.count() == 0
print("vercel build check: function starts, database readable by topnotch_app")
PY
