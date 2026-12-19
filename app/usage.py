"""Records what each AI call used (tokens, searches) so the service engine can cost it.

Engine code calls `record(...)` after every successful API response. Nothing is stored unless a caller
has opened `collect()`: the Django service engine does, and writes one ledger row per call. Worker
threads must run inside a copy of the caller's context (`contextvars.copy_context().run`).
"""
from __future__ import annotations

import contextvars
from contextlib import contextmanager

_sink: contextvars.ContextVar[list | None] = contextvars.ContextVar("ai_usage_sink", default=None)


def record(provider: str, model: str, input_tokens: int | None, output_tokens: int | None,
           searches: int = 0) -> None:
    """`None` tokens mean the provider's response had no usage report: kept visible, never guessed."""
    sink = _sink.get()
    if sink is None:
        return
    sink.append({
        "provider": provider, "model": model or "",
        "input_tokens": int(input_tokens or 0), "output_tokens": int(output_tokens or 0),
        "searches": int(searches or 0),
        "usage_missing": input_tokens is None or output_tokens is None,
    })


@contextmanager
def collect():
    calls: list[dict] = []
    token = _sink.set(calls)
    try:
        yield calls
    finally:
        _sink.reset(token)
