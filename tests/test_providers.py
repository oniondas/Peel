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


def test_auth_and_missing_model_errors_are_fatal():
    from peel.providers.base import ProviderFatal, raise_for

    for code in (401, 402, 403, 404):
        with pytest.raises(ProviderFatal):
            raise_for(httpx.Response(code, text="no"), "x")
    with pytest.raises(ProviderError) as e:
        raise_for(httpx.Response(429, text="slow down"), "x")
    assert not isinstance(e.value, ProviderFatal) and e.value.retryable


def test_a_rejected_key_stops_the_night_with_a_reason(workdir):
    from conftest import demo_cfg, make_night
    from peel.providers.base import ProviderFatal

    class Rejecting:
        name, model, billing = "anthropic", "claude-haiku-5-5", "metered"

        async def complete(self, req):
            raise ProviderFatal("anthropic: the API key was rejected (HTTP 401)")

    n = make_night(workdir, cfg=demo_cfg(workdir, rounds=1))
    n.gw._provider = lambda name, model: Rejecting()
    st = asyncio.run(n.run())
    assert st["status"] == "failed"
    assert any("API key was rejected" in x for x in st["notes"])
    assert (workdir / "runs" / "r1" / "brief.md").exists()


def test_a_dead_provider_hands_the_night_to_the_fallback_and_replays(workdir):
    from conftest import demo_cfg, make_night
    from peel.pipeline import ranking_fingerprint
    from peel.providers.base import ProviderFatal

    class Rejecting:
        name, model, billing = "anthropic", "claude-haiku-5-5", "metered"

        async def complete(self, req):
            raise ProviderFatal("anthropic: the account has no credit (HTTP 402)")

    cas = workdir / "fb.jsonl"
    n = make_night(workdir, cassette=cas, cfg=demo_cfg(workdir, rounds=1), provider="anthropic",
                   ONION_FALLBACK_PROVIDER="scripted", ANTHROPIC_API_KEY="k")
    real = n.gw._provider
    n.gw._provider = lambda name, model: Rejecting() if name == "anthropic" else real(name, model)
    st = asyncio.run(n.run())
    assert st["status"] == "done" and st["hypotheses"]
    trace = (workdir / "runs" / "r1" / "trace.jsonl").read_text()
    assert '"provider.fallback"' in trace
    assert any("moved to scripted" in x for x in st["notes"])
    n.cassette.write_meta(fingerprint=ranking_fingerprint(st))

    r = make_night(workdir, mode="replay", cassette=cas, run="r2")
    assert ranking_fingerprint(asyncio.run(r.run())) == ranking_fingerprint(st)


def test_exact_key_name_beats_a_same_name_in_other_case(tmp_path, monkeypatch):
    monkeypatch.setenv("Openrouter_api_key", "hosted")
    monkeypatch.setenv("OPENROUTER_API_KEY", "explicit")
    assert Settings.load(tmp_path).get("OPENROUTER_API_KEY") == "explicit"


def test_reworded_duplicate_titles_overlap():
    from peel.pipeline import TITLE_DUP, title_overlap

    assert title_overlap("Sinkhorn-normalized router logits as a cheap, loss-free balancing step",
                         "Sinkhorn-normalized router logits as a loss-free balancer") >= TITLE_DUP
    # an evolved child that keeps its parent's topic is not a duplicate
    assert title_overlap("Passage-Level Entailment Filter with Abstention Cuts Unsupported Citations",
                         "Passage-Level Entailment Verification with Calibrated Abstention for Literature Review Citations") < TITLE_DUP


def test_a_running_night_with_a_silent_trace_shows_as_interrupted(tmp_path):
    import os
    import time

    from peel.server import STALE_S, live_status

    (tmp_path / "state.json").write_text("{}")
    (tmp_path / "trace.jsonl").write_text("")
    assert live_status(tmp_path, "running") == "running"
    old = time.time() - STALE_S - 5
    os.utime(tmp_path / "trace.jsonl", (old, old))
    assert live_status(tmp_path, "running") == "interrupted"
    assert live_status(tmp_path, "done") == "done"
