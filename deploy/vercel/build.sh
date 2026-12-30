#!/bin/sh
# Vercel build (vercel.json): checks, migrations and static files. Runs before each production deploy.
# A failed check stops the deploy and the live site keeps running the previous version.
set -eu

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

python3 -m pip install --quiet --disable-pip-version-check -r requirements.txt

# Same checks as the Docker start-up (rules 10, 17): deploy warnings fail, and the site's own database
# role (DATABASE_URL, topnotch_app) must obey row-level security (core/checks.py).
python3 manage.py check --deploy --database default --fail-level WARNING

# Migrations run as topnotch_owner, which owns the tables; the site itself never has that password.
DATABASE_URL="$MIGRATION_DATABASE_URL" python3 manage.py migrate --noinput
DATABASE_URL="$MIGRATION_DATABASE_URL" python3 deploy/vercel/grant_app_role.py

# Static files: Vercel serves them from vercel_static/static/ (vercel.json routes /static/).
python3 manage.py collectstatic --noinput --clear --verbosity 0
rm -rf vercel_static && mkdir -p vercel_static && cp -R staticfiles vercel_static/static
echo "vercel build: checks passed, migrations applied, static files collected"
