from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "core"
    verbose_name = "Public site"

    def ready(self):
        from . import checks  # noqa: F401  (deploy check: the database role must obey row-level security)
