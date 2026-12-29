"""Row-level security (rule 1) for the accounts tables, and the SQL helpers every policy uses.

See accounts/rls.py. Membership rows are also visible to their own user (needed to find the user's
organisations), but a membership can only be written for one of the user's organisations.
"""
from django.db import migrations

from accounts.rls import FUNCTIONS_REVERSE_SQL, FUNCTIONS_SQL, ORG_COLUMN, disable_sql, enable_sql

TABLES = {
    "accounts_organisation": {"using": "id = ANY (app_org_ids())"},
    "accounts_membership": {"using": f"{ORG_COLUMN} OR user_id = app_user_id()", "check": ORG_COLUMN},
    "accounts_serviceprofile": {},
}


class Migration(migrations.Migration):
    dependencies = [("accounts", "0002_serviceprofile")]

    operations = [migrations.RunSQL(FUNCTIONS_SQL, FUNCTIONS_REVERSE_SQL)] + [
        migrations.RunSQL(enable_sql(table, **options), disable_sql(table)) for table, options in TABLES.items()
    ]
