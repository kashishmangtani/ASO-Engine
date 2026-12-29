"""Row-level security (rule 1) for core tables that hold an organisation's data (accounts/rls.py).

Orders without an organisation (the self-serve website audit) are reached only through their
private token, inside `system_access`; customer requests never see them.
"""
from django.db import migrations

from accounts.rls import disable_sql, enable_sql

TABLES = ["core_order", "core_aispend"]


class Migration(migrations.Migration):
    dependencies = [("core", "0005_aispend"), ("accounts", "0003_row_level_security")]

    operations = [migrations.RunSQL(enable_sql(table), disable_sql(table)) for table in TABLES]
