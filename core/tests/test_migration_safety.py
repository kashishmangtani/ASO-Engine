"""Every new migration must keep working with the previous release's code (production readiness item 27).

A failed deploy rolls back the code but never the database (scripts/deploy.sh, docs/runbooks/rollback.md), so the
previous release must still run against the new schema. These operations break that and are refused unless the
migration file says why it is safe with a module-level ROLLBACK_SAFE = "reason":
- removing or renaming a column or table (the old code still reads it);
- adding a required column without a database default (the old code's inserts leave it empty and fail);
- changing a column to required (the old code may still write empty values).
The usual way round is two releases: first stop using it (or add it as nullable), then remove it (or require it).
Migrations that shipped before this check are listed in REVIEWED.
"""
from django.db import migrations, models
from django.db.migrations.loader import MigrationLoader
from django.test import SimpleTestCase

OUR_APPS = {"accounts", "billing", "core"}
REVIEWED = {
    "accounts.0001_initial", "accounts.0002_serviceprofile", "accounts.0003_row_level_security",
    "billing.0001_initial", "billing.0002_row_level_security",
    "core.0001_initial", "core.0002_order_webhookevent", "core.0003_auditlog",
    "core.0004_order_organisation_order_product_alter_order_website", "core.0005_aispend",
    "core.0006_row_level_security", "core.0007_order_report_job", "core.0008_aispend_order",
}
REMOVALS = (migrations.RemoveField, migrations.DeleteModel, migrations.RenameField, migrations.RenameModel)


def unsafe_operations(migration) -> list[str]:
    created = {op.name.lower() for op in migration.operations if isinstance(op, migrations.CreateModel)}
    problems = []
    for op in migration.operations:
        if isinstance(op, REMOVALS):
            problems.append(f"{type(op).__name__} {op.describe()}")
        elif isinstance(op, migrations.AddField) and op.model_name.lower() not in created:
            field = op.field
            required = not field.null and not field.many_to_many
            if required and getattr(field, "db_default", models.NOT_PROVIDED) is models.NOT_PROVIDED:
                problems.append(f"required column without db_default: {op.describe()}")
        elif isinstance(op, migrations.AlterField) and not op.field.null and not op.field.many_to_many:
            problems.append(f"column may become required: {op.describe()}")
    return problems


class MigrationRollbackSafetyTests(SimpleTestCase):
    def test_new_migrations_keep_the_previous_release_working(self):
        loader = MigrationLoader(None, ignore_no_migrations=True)
        found = []
        for (app, name), migration in sorted(loader.disk_migrations.items()):
            key = f"{app}.{name}"
            if app not in OUR_APPS or key in REVIEWED:
                continue
            if getattr(__import__(migration.__module__, fromlist=["_"]), "ROLLBACK_SAFE", ""):
                continue
            found += [f"{key}: {p}" for p in unsafe_operations(migration)]
        self.assertEqual(found, [], "split these over two releases, or explain with ROLLBACK_SAFE = '...'"
                                   " (docs/runbooks/rollback.md)")

    def test_the_check_catches_each_unsafe_kind(self):


        class Fake(migrations.Migration):
            operations = [
                migrations.RemoveField("order", "website"),
                migrations.RenameField("order", "email", "contact_email"),
                migrations.DeleteModel("lead"),
                migrations.AddField("order", "notes", models.TextField()),
                migrations.AlterField("order", "website", models.CharField(max_length=300)),
                migrations.AddField("order", "fine", models.TextField(null=True)),
                migrations.AddField("order", "flag", models.BooleanField(db_default=False)),
            ]
        self.assertEqual(len(unsafe_operations(Fake("x", "core"))), 5)

    def test_reviewed_migrations_still_exist(self):
        loader = MigrationLoader(None, ignore_no_migrations=True)
        on_disk = {f"{a}.{n}" for a, n in loader.disk_migrations}
        self.assertFalse(REVIEWED - on_disk)
