"""Celery: background jobs (the paid audit report). The queue is the Redis we already run (REDIS_URL).

Worker:  celery -A topnotch worker --concurrency 2 --loglevel INFO   (the `worker` service in deploy/)
"""
import os

from celery import Celery, signals

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "topnotch.settings")

app = Celery("topnotch")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()


# One request ID follows a job from the request that queued it into the worker's logs (topnotch/observability.py).
_context_tokens: dict[str, tuple] = {}


@signals.before_task_publish.connect
def _send_request_id(headers=None, **_):
    from .observability import request_id_var
    if headers is not None and request_id_var.get():
        headers["request_id"] = request_id_var.get()


@signals.task_prerun.connect
def _start_task_context(task_id=None, task=None, **_):
    from .observability import new_request_id, request_id_var
    incoming = getattr(task.request, "request_id", None) if task is not None else None
    request_id = incoming or request_id_var.get() or new_request_id()
    _context_tokens[task_id] = (request_id_var.set(request_id),)


@signals.task_postrun.connect
def _end_task_context(task_id=None, **_):
    from .observability import request_id_var
    tokens = _context_tokens.pop(task_id, None)
    if tokens:
        request_id_var.reset(tokens[0])
