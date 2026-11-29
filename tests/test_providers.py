"""Provider wiring that only shows up with real keys: key names, OpenRouter's
free-model churn, and metered models with no known price."""

import asyncio
import json

import httpx
import pytest

from peel.config import Settings
from peel.cost import BudgetExceeded, CostMeter
from peel.llm import default_model
from peel.providers.base import LLMRequest, ProviderError
from peel.providers.http import OpenRouterProvider


def test_hosted_key_names_are_accepted(tmp_path, monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("Claude_api_key", "sk-ant-x")
    monkeypatch.setenv("Openrouter_api_key", "sk-or-x")
    s = Settings.load(tmp_path)
    assert s.get("ANTHROPIC_API_KEY") == "sk-ant-x"
    assert s.get("OPENROUTER_API_KEY") == "sk-or-x"


def test_canonical_key_wins_over_alias(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "canon")
    monkeypatch.setenv("CLAUDE_API_KEY", "alias")
    assert Settings.load(tmp_path).get("ANTHROPIC_API_KEY") == "canon"


def test_anthropic_defaults_to_haiku(tmp_path, monkeypatch):
    for k in ("ONION_ANTHROPIC_MODEL", "ONION_ANTHROPIC_STRONG_MODEL"):
        monkeypatch.delenv(k, raising=False)
    s = Settings.load(tmp_path)
    assert default_model(s, "anthropic", "generate") == "claude-haiku-5-5"
    assert default_model(s, "anthropic", "debate") == "claude-haiku-5-5"
    s.env["ONION_ANTHROPIC_STRONG_MODEL"] = "claude-sonnet-5-5"
    assert default_model(s, "anthropic", "debate") == "claude-sonnet-5-5"


def _openrouter(model, handler):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OpenRouterProvider(model, client, "k")


def test_openrouter_sends_a_fallback_chain_and_reports_the_served_model():
    seen = {}

    def handler(req):
        seen.update(json.loads(req.content))
        return httpx.Response(200, json={"model": "b:free", "choices": [{"message": {"content": "{}"}}],
                                          "usage": {"prompt_tokens": 3, "completion_tokens": 2, "cost": 0}})

    p = _openrouter("a:free, b:free", handler)
    assert p.billing == "free"
    r = asyncio.run(p.complete(LLMRequest("generate", "s", "p")))
    assert seen["model"] == "a:free" and seen["models"] == ["b:free"]
    assert r.model == "b:free" and r.notional_usd == 0.0


def test_openrouter_chain_with_a_paid_model_is_metered():
    assert _openrouter("a:free,paid/model", lambda r: None).billing == "metered"


def test_openrouter_error_body_raises():
    p = _openrouter("a:free", lambda r: httpx.Response(200, json={"error": {"code": 429, "message": "rate"}}))
    with pytest.raises(ProviderError) as e:
        asyncio.run(p.complete(LLMRequest("generate", "s", "p")))
    assert e.value.retryable


def test_metered_model_with_no_price_is_refused():
    with pytest.raises(BudgetExceeded):
        CostMeter().preflight("metered", "someone/paid-model", 100, 100)


def test_openrouter_turns_reasoning_off_by_default():
    seen = {}

    def handler(req):
        seen.update(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    asyncio.run(_openrouter("a:free", handler).complete(LLMRequest("generate", "s", "p")))
    assert seen["reasoning"] == {"enabled": False}


def test_anthropic_leaves_room_for_thinking():
    from peel.providers.http import AnthropicProvider

    seen = {}

    def handler(req):
        seen.update(json.loads(req.content))
        return httpx.Response(200, json={"content": [{"type": "text", "text": "{}"}], "stop_reason": "end_turn",
                                          "usage": {"input_tokens": 1, "output_tokens": 1}})

    p = AnthropicProvider("claude-haiku-5-5", httpx.AsyncClient(transport=httpx.MockTransport(handler)), "k")
    asyncio.run(p.complete(LLMRequest("debate", "s", "p", max_tokens=900)))
    assert seen["max_tokens"] == 900 + p.extra_tokens
