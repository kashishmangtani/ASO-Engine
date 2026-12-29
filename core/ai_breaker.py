"""Circuit breaker for AI models: stop calling a model that keeps failing (production readiness item 14).

After FAILURES outage-type errors from one model within WINDOW seconds, the breaker for that model opens for
OPEN_FOR seconds: callers skip it (and try the fallback model, or wait) instead of spending time and retries
on a provider that is down. Counters live in the shared cache (Redis in production), so every worker sees them.
"""
import logging

from django.core.cache import cache

log = logging.getLogger("topnotch.ai_breaker")

FAILURES = 5
WINDOW = 10 * 60
OPEN_FOR = 5 * 60


def _fail_key(model: str) -> str:
    return f"ai-breaker:fail:{model}"


def _open_key(model: str) -> str:
    return f"ai-breaker:open:{model}"


def is_open(model: str) -> bool:
    return bool(cache.get(_open_key(model)))


def record_success(model: str) -> None:
    cache.delete(_fail_key(model))


def record_failure(model: str) -> None:
    cache.add(_fail_key(model), 0, WINDOW)
    try:
        count = cache.incr(_fail_key(model))
    except ValueError:                        # the key expired between add and incr
        cache.set(_fail_key(model), 1, WINDOW)
        count = 1
    if count >= FAILURES and cache.add(_open_key(model), 1, OPEN_FOR):
        cache.delete(_fail_key(model))
        # ERROR level emails the alert addresses (topnotch.alerts).
        log.error("AI circuit breaker opened for %s after %s failures in %s minutes; skipping it for %s minutes",
                  model, count, WINDOW // 60, OPEN_FOR // 60)
