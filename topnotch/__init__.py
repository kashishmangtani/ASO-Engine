from .celery import app as celery_app  # noqa: E402  (loads the Celery app with Django)

__all__ = ("celery_app",)
