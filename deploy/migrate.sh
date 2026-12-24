#!/bin/sh
# One-shot database migration, run by the `migrate` service before the website starts.
# It connects as topnotch_owner (allowed to change tables); the website itself never has that password.
set -eu
python manage.py check --deploy --fail-level WARNING
python manage.py migrate --noinput
