"""Celery: background jobs (the paid audit report). The queue is the Redis we already run (REDIS_URL).

Worker:  celery -A topnotch worker --concurrency 2 --loglevel INFO   (the `worker` service in deploy/)
"""
import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "topnotch.settings")

app = Celery("topnotch")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
