"""Model settings: Haiku 5.5 for high-volume work, Opus 5.5 for strategy, with model-specific request options."""
import json
from types import SimpleNamespace

import pytest

from app import advisor, config, engines, factcheck, leadgen, llm


class FakeAPI:
    def __init__(self, calls, payload):
        self.calls, self.payload = calls, payload

    def create(self, **kw):
        self.calls.append(kw)
        block = SimpleNamespace(type="text", text=self.payload, citations=[])
        return SimpleNamespace(content=[block], stop_reason="end_turn")


class FakeClient:
    def __init__(self, calls, payload):
        self.messages = FakeAPI(calls, payload)
        self.beta = SimpleNamespace(messages=FakeAPI(calls, payload))


@pytest.fixture()
def fake(monkeypatch):
    calls = []
    state = {"payload": "Answer text"}
    monkeypatch.setattr(llm.anthropic, "Anthropic", lambda **kw: FakeClient(calls, state["payload"]))
    monkeypatch.setattr(engines.anthropic, "Anthropic", lambda **kw: FakeClient(calls, state["payload"]))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    return calls, state


def test_defaults():
    assert config.CLAUDE_FAST_MODEL == "claude-haiku-5-5"
    assert config.CLAUDE_MODEL == "claude-opus-5-5"


def test_model_specific_options():
    assert not llm.supports_fallbacks("claude-haiku-5-5")
    assert llm.supports_fallbacks("claude-opus-5-5") and llm.supports_fallbacks("claude-sonnet-5-5")
    assert llm.search_tool("claude-haiku-5-5")["type"] == "web_search_20250305"
    assert llm.search_tool("claude-opus-5-5")["type"] == "web_search_20260209"
    assert llm.search_tool("claude-sonnet-5-5", 3)["max_uses"] == 3


def test_tracking_uses_haiku_without_fallbacks(fake):
    calls, _ = fake
    ans = engines.ask_claude("best dentist in Pune")
    assert ans.text == "Answer text" and not ans.error
    kw = calls[-1]
    assert kw["model"] == "claude-haiku-5-5"
    assert "fallbacks" not in kw and "betas" not in kw
    assert kw["tools"][0]["type"] == "web_search_20250305" and kw["tools"][0]["max_uses"] == 3
    assert kw["output_config"]["effort"] == "medium"
    assert "current date" in kw["system"]


def test_tracking_on_opus_keeps_fallbacks(fake, monkeypatch):
    calls, _ = fake
    monkeypatch.setattr(config, "CLAUDE_FAST_MODEL", "claude-opus-5-5")
    engines.ask_claude("q")
    kw = calls[-1]
    assert kw["fallbacks"] == "default" and kw["tools"][0]["type"] == "web_search_20260209"
    assert kw["output_config"]["effort"] == "low"


def test_grading_and_drafts_use_fast_model(fake):
    calls, state = fake
    state["payload"] = json.dumps({"verdict": "correct", "explanation": "ok", "wrong_claims": []})
    factcheck.grade("X", [{"question": "q", "answer": "a"}], "q", "a", "answer")
    assert calls[-1]["model"] == "claude-haiku-5-5" and "fallbacks" not in calls[-1]
    state["payload"] = json.dumps({s: f"{s} text" for s in leadgen.STEPS})
    p = {"segment": "saas", "name": "Priya Nair", "company": "Ledgerly", "city": "London"}
    drafts, source = leadgen.draft_messages(p, {}, {})
    assert source == "claude" and calls[-1]["model"] == "claude-haiku-5-5"


def test_strategy_stays_on_opus(monkeypatch):
    seen = {}

    class Stream:
        def __enter__(self):
            return SimpleNamespace(get_final_message=lambda: SimpleNamespace(
                stop_reason="end_turn", content=[SimpleNamespace(type="text", text="Plan")]))

        def __exit__(self, *a):
            return False

    class API:
        def stream(self, **kw):
            seen.update(kw)
            return Stream()

    monkeypatch.setattr(advisor.anthropic, "Anthropic",
                        lambda: SimpleNamespace(messages=API(), beta=SimpleNamespace(messages=API())))
    assert advisor._ask("plan") == "Plan"
    assert seen["model"] == "claude-opus-5-5" and seen["fallbacks"] == "default"
