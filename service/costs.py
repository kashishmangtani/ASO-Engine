"""Estimated price of each AI call, from the providers' published list prices.

A price in US dollars per million tokens equals millionths of a dollar ("micro-USD") per token, so
costs are exact integers. Checked 2026-12-20: OpenAI and Google from their own pricing pages, Claude
from Anthropic's model table; Perplexity from the costing sheet (Sonar, low search context).
Free allowances (Gemini's 5,000 searches a month) are ignored, so estimates err on the high side.
Update this table whenever a price or a model changes; tests fail if a default model is unpriced.
"""

# model: (input per token, output per token, per search or request), all in micro-USD
RATES = {
    "claude-haiku-5-5": (0.10, 0.50, 10_000),
    "claude-opus-5-5": (4.00, 20.00, 10_000),
    "gpt-6.2-sol": (2.00, 10.00, 10_000),
    "gemini-3.5-flash-lite": (0.30, 2.50, 14_000),
    "sonar": (1.00, 1.00, 5_000),
}


def rate_for(model: str):
    """Exact match, else the longest known model name the reported one starts with (dated versions)."""
    if model in RATES:
        return RATES[model]
    matches = [k for k in RATES if model.startswith(k)]
    return RATES[max(matches, key=len)] if matches else None


def cost_micro_usd(model: str, input_tokens: int, output_tokens: int, searches: int) -> int | None:
    rate = rate_for(model)
    if rate is None:
        return None
    inp, out, search = rate
    return round(input_tokens * inp + output_tokens * out + searches * search)
