import os

from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "accounts"
    verbose_name = "Accounts and organisations"

    def ready(self):
        from django.conf import settings

        from . import signals  # noqa: F401  (audit log receivers, rule 12)
        # Honoured only under the test settings module, so it can never switch on in production.
        if settings.RLS_TEST_SYSTEM_DEFAULT and os.environ.get("DJANGO_SETTINGS_MODULE") == "topnotch.settings_test":
            from django.db.backends.signals import connection_created

            def _bypass_for_test_setup(sender, connection, **kwargs):
                if connection.vendor == "postgresql":
                    with connection.cursor() as cursor:
                        cursor.execute("SELECT set_config('app.rls_bypass', 'on', false)")

            connection_created.connect(_bypass_for_test_setup, weak=False, dispatch_uid="rls_test_default")
