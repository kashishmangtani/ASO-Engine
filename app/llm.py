"""Shared Claude helpers: one place for model settings, refusal handling and structured output."""
from __future__ import annotations

import json
import os

import anthropic

from . import config


def claude_enabled() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))


def structured(prompt: str, schema: dict, system: str, effort: str = "low") -> dict:
    """Ask Claude for JSON that matches `schema`. Raises RuntimeError on refusal or truncation."""
    client = anthropic.Anthropic()
    response = client.beta.messages.create(
        model=config.CLAUDE_MODEL,
        max_tokens=16000,
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system=system,
        messages=[{"role": "user", "content": prompt}],
    )
    if response.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("Claude's response was cut off")
    text = next(b.text for b in response.content if b.type == "text")
    return json.loads(text)
