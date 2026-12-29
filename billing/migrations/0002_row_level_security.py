"""Row-level security (rule 1) for subscriptions and their charges (accounts/rls.py)."""
from django.db import migrations

from accounts.rls import disable_sql, enable_sql

CHARGE_OF_OWN_SUBSCRIPTION = (
    "EXISTS (SELECT 1 FROM billing_subscription s"
    " WHERE s.id = subscription_id AND s.organisation_id = ANY (app_org_ids()))"
)


class Migration(migrations.Migration):
    dependencies = [("billing", "0001_initial"), ("accounts", "0003_row_level_security")]

    operations = [
        migrations.RunSQL(enable_sql("billing_subscription"), disable_sql("billing_subscription")),
        migrations.RunSQL(enable_sql("billing_subscriptioncharge", using=CHARGE_OF_OWN_SUBSCRIPTION),
                          disable_sql("billing_subscriptioncharge")),
    ]
