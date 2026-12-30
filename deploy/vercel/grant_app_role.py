"""Let topnotch_app read and write the tables topnotch_owner creates (Vercel builds; rule 1).

On the Docker server deploy/db/init-roles.sh does this once as the database superuser. Hosted
Postgres (Neon) gives no superuser, so the owner grants access to its own tables after each
migration. Role names are fixed constants, never user input. Safe to run again.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "topnotch.settings")

import django  # noqa: E402

django.setup()

from django.db import connection  # noqa: E402

STATEMENTS = [
    "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO topnotch_app",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO topnotch_app",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO topnotch_app",
    "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO topnotch_app",
]

with connection.cursor() as cursor:
    cursor.execute("SELECT current_user")
    if cursor.fetchone()[0] != "topnotch_owner":
        sys.exit("grant_app_role: MIGRATION_DATABASE_URL must connect as topnotch_owner")
    for sql in STATEMENTS:
        cursor.execute(sql)
print("grant_app_role: topnotch_app can use every table")
