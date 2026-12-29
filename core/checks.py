"""Deploy check: the site's database role must obey row-level security (rule 1).

Postgres skips every row-level security policy for superusers and roles with BYPASSRLS, so running
the site as one would silently switch off the database-level separation of organisations.
deploy/entrypoint.sh runs `check --deploy --database default`, so the site refuses to start then.
"""
from django.core.checks import Error, Tags, register
from django.db import connections


@register(Tags.database, deploy=True)
def database_role_obeys_row_level_security(app_configs=None, databases=None, **kwargs):
    errors = []
    for alias in databases or []:
        conn = connections[alias]
        if conn.vendor != "postgresql":
            continue
        with conn.cursor() as cursor:
            cursor.execute("SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
            row = cursor.fetchone()
        if row is None or row[1] or row[2]:
            errors.append(Error(
                f"The database role {row[0] if row else '(unknown)'} is a superuser or has BYPASSRLS, "
                "so Postgres would skip row-level security.",
                hint="Connect the site as the topnotch_app role (deploy/db/init-roles.sh, docs/18-deployment.md).",
                id="topnotch.E001",
            ))
    return errors
