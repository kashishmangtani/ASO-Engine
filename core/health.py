"""Readiness (production readiness item 30): is every part the site depends on working, not just running?

/healthz stays the quick "is it up?" check the container health check and deploy.sh use (database and cache).
/readyz is for the uptime monitor and runs every check below. Neither ever calls Claude: the AI check reads the
circuit breakers, which open on their own after repeated outages (core/ai_breaker.py).
"""
import time

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from . import ai_breaker

HEARTBEAT_KEY = "worker:heartbeat"
WORKER_STALE_SECONDS = 300          # the worker's beat writes the heartbeat every minute


def record_worker_heartbeat() -> None:
    cache.set(HEARTBEAT_KEY, time.time(), timeout=3600)


def problems() -> list[str]:
    """Names of what isn't ready (empty when everything is). Names only: never values or messages."""
    found = []
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        executor = MigrationExecutor(connection)
        if executor.migration_plan(executor.loader.graph.leaf_nodes()):
            found.append("migrations_pending")
    except Exception:  # noqa: BLE001 (any failure means "not ready")
        found.append("database")
    try:
        cache.set("readyz", "1", timeout=30)
        if cache.get("readyz") != "1":
            found.append("cache")
        beat = cache.get(HEARTBEAT_KEY)
        # Jobs that run inside the request (Vercel, local development) need no worker.
        if settings.JOBS_NEED_WORKER and (beat is None or time.time() - float(beat) > WORKER_STALE_SECONDS):
            found.append("worker")
    except Exception:  # noqa: BLE001
        found.append("cache")
    models = [m for m in (settings.AUDIT_REPORT_MODEL, settings.AUDIT_REPORT_FALLBACK_MODEL) if m]
    try:
        if models and all(ai_breaker.is_open(m) for m in models):
            found.append("ai_models")
    except Exception:  # noqa: BLE001 (the breakers live in the cache)
        if "cache" not in found:
            found.append("cache")
    return found
