"""Shared Claude helpers: model choice, model-specific request options, refusal handling, structured output.

Two model settings (config.py / .env):
- CLAUDE_FAST_MODEL (default Claude Haiku 5.5): high-volume work: visibility tracking, Fact-Check
  grading, fact-sheet drafting, lead-generator messages.
- CLAUDE_MODEL (default Claude Opus 5.5): low-volume reasoning: action plans, prompt suggestions.
"""
from __future__ import annotations

import json
import os
from datetime import date

import anthropic

from . import config, usage

# Models that support the newer web search tool (dynamic filtering). Others use the basic version.
_DYNAMIC_SEARCH_PREFIXES = ("claude-opus-5", "claude-opus-4-8", "claude-opus-4-7", "claude-opus-4-6",
                            "claude-sonnet-5", "claude-sonnet-4-6", "claude-fable", "claude-mythos")


def claude_enabled() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))


def is_haiku(model: str) -> bool:
    return model.startswith("claude-haiku")


def supports_fallbacks(model: str) -> bool:
    """Server-side refusal fallbacks. Claude Haiku 5.5 has none: a fallback list returns a 400."""
    return not is_haiku(model)


def search_tool(model: str, max_uses: int = 3) -> dict:
    kind = "web_search_20260209" if model.startswith(_DYNAMIC_SEARCH_PREFIXES) else "web_search_20250305"
    return {"type": kind, "name": "web_search", "max_uses": max_uses}


def search_system_prompt() -> str:
    """Haiku grounds web-search answers more reliably when it knows today's date."""
    return f"The current date is {date.today().isoformat()}."


def messages_api(client: anthropic.Anthropic, model: str):
    """Return (messages namespace, extra kwargs) for this model."""
    if supports_fallbacks(model):
        return client.beta.messages, {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
    return client.messages, {}


def record_usage(response, model: str) -> None:
    """Report one Claude response's tokens and web searches to the usage ledger (app/usage.py)."""
    u = getattr(response, "usage", None)
    stu = getattr(u, "server_tool_use", None)
    usage.record("anthropic", getattr(response, "model", None) or model,
                 getattr(u, "input_tokens", None), getattr(u, "output_tokens", None),
                 searches=getattr(stu, "web_search_requests", 0) or 0)


def structured(prompt: str, schema: dict, system: str, effort: str = "low", model: str | None = None) -> dict:
    """Ask Claude for JSON that matches `schema`. Raises RuntimeError on refusal or truncation."""
    model = model or config.CLAUDE_FAST_MODEL
    client = anthropic.Anthropic()
    api, extra = messages_api(client, model)
    response = api.create(
        model=model,
        max_tokens=16000,
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        system=system,
        messages=[{"role": "user", "content": prompt}],
        **extra,
    )
    record_usage(response, model)
    if response.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("Claude's response was cut off")
    text = next(b.text for b in response.content if b.type == "text")
    return json.loads(text)
