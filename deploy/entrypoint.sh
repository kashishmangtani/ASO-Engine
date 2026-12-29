#!/bin/sh
# Start-up for the web container. Refuses to start if the production security checks fail (rules 10, 17).
set -eu

# topnotch/settings.py already refuses to load without secrets; this also fails on any deploy warning,
# and (--database) if the database role could skip row-level security (core/checks.py).
# Migrations already ran in the one-shot `migrate` service, as a different database role.
python manage.py check --deploy --database default --fail-level WARNING
python manage.py collectstatic --noinput --clear --verbosity 0

# Only Caddy can reach this port (the container publishes nothing), and Caddy overwrites
# X-Forwarded-For with the verified client IP, so trusting the proxy headers here is safe.
exec uvicorn topnotch.asgi:application \
    --host 0.0.0.0 --port 8000 \
    --workers "${WEB_WORKERS:-2}" \
    --proxy-headers --forwarded-allow-ips='*' \
    --no-server-header
