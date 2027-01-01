#!/bin/sh
# Vercel build (vercel.json): checks, migrations and static files. Runs before each production deploy.
# A failed check stops the deploy and the live site keeps running the previous version.
# It must stay at the top of the repository: Vercel runs it from the folder it is in, and publishes its
# output under that folder's path (from deploy/vercel/ the styles would land at /deploy/vercel/static/).
set -eu
cd "$(dirname "$0")"

# Every deploy uses the production database, so only production builds may run (no previews).
if [ "${VERCEL_ENV:-}" != "production" ]; then
    echo "Refusing to build: VERCEL_ENV is '${VERCEL_ENV:-unset}'. Only the production branch (main) deploys." >&2
    exit 1
fi
: "${MIGRATION_DATABASE_URL:?set MIGRATION_DATABASE_URL (the topnotch_owner connection string) in Vercel}"
# Row-level security keeps the organisation in a session setting (accounts/rls.py). A transaction-pooled
# connection (Neon's "-pooler" host) would mix sessions between visitors, so only direct connections are allowed.
case "${DATABASE_URL:-}${MIGRATION_DATABASE_URL}" in
    *-pooler.*) echo "Refusing to build: use Neon's direct connection strings, not the -pooler ones." >&2; exit 1 ;;
esac

# The Python version the tests run on (.python-version; Vercel's function uses the same file), in an
# environment outside the project so it is never packed into the function. uv is on Vercel's build image.
PATH="$PATH:/usr/local/bin:/uv/python/bin"; export PATH
if ! command -v uv >/dev/null 2>&1; then
    echo "Refusing to build: uv was not found on the build machine." >&2
    exit 1
fi
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
uv venv --quiet --python "$(cat .python-version)" "$WORK/venv"
uv pip install --quiet --python "$WORK/venv/bin/python" -r requirements.txt
PY="$WORK/venv/bin/python"

# Same checks as the Docker start-up (rules 10, 17): deploy warnings fail, and the site's own database
# role (DATABASE_URL, topnotch_app) must obey row-level security (core/checks.py).
"$PY" manage.py check --deploy --database default --fail-level WARNING

# Migrations run as topnotch_owner, which owns the tables; the site itself never has that password.
DATABASE_URL="$MIGRATION_DATABASE_URL" "$PY" manage.py migrate --noinput
DATABASE_URL="$MIGRATION_DATABASE_URL" "$PY" deploy/vercel/grant_app_role.py

# Static files: Vercel serves them from vercel_static/static/ (vercel.json routes /static/).
"$PY" manage.py collectstatic --noinput --clear --verbosity 0
rm -rf vercel_static && mkdir -p vercel_static && cp -R staticfiles vercel_static/static
echo "vercel build: checks passed, migrations applied, static files collected"
