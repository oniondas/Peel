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


def _fake_gemini(tmp_path, monkeypatch, reply: str):
    import os
    import stat

    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "gemini.log"
    script = bindir / "gemini"
    script.write_text(f"""#!/usr/bin/env python3
import json, os, sys
stdin = sys.stdin.read()
cwd = os.getcwd()
json.dump({{"argv": sys.argv[1:], "stdin": stdin, "cwd": cwd,
           "settings": json.load(open(os.path.join(cwd, ".gemini", "settings.json"))),
           "system": open(os.environ["GEMINI_SYSTEM_MD"]).read(),
           "trust": os.environ.get("GEMINI_CLI_TRUST_WORKSPACE")}}, open({str(log)!r}, "w"))
print("Warning: 256-color support not detected.")
print({reply!r})
""")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    return log


def test_gemini_cli_runs_tool_less_with_the_prompt_on_stdin(tmp_path, monkeypatch):
    from peel.providers.cli import GeminiCLIProvider

    reply = json.dumps({"response": '{"ok": 1}', "stats": {"models": {"gemini-3-flash": {"tokens": {"prompt": 120, "candidates": 7, "thoughts": 3}}}}})
    log = _fake_gemini(tmp_path, monkeypatch, reply)
    r = asyncio.run(GeminiCLIProvider("").complete(LLMRequest(role="generate", system="SYS", prompt="secret prompt", json=True)))
    seen = json.loads(log.read_text())
    assert r.text == '{"ok": 1}' and r.model == "gemini-3-flash" and r.billing == "subscription"
    assert (r.input_tokens, r.output_tokens) == (120, 10)
    assert seen["stdin"] == "secret prompt" and "secret prompt" not in " ".join(seen["argv"])
    assert seen["settings"]["tools"]["core"] == ["peel_no_tools"] and seen["settings"]["mcp"]["allowed"] == ["peel_no_servers"]
    assert seen["system"].startswith("SYS") and "JSON" in seen["system"]
    assert "--approval-mode" in seen["argv"] and seen["argv"][seen["argv"].index("--approval-mode") + 1] == "plan"
    assert seen["trust"] == "true"


def test_gemini_cli_quota_error_is_retryable(tmp_path, monkeypatch):
    from peel.providers.cli import GeminiCLIProvider

    _fake_gemini(tmp_path, monkeypatch, json.dumps({"error": {"type": "Error", "message": "Quota exceeded (429)", "code": 429}}))
    with pytest.raises(ProviderError) as e:
        asyncio.run(GeminiCLIProvider("gemini-3-pro").complete(LLMRequest(role="debate", system="S", prompt="p")))
    assert e.value.retryable


def test_plan_clis_default_to_the_plan_model(tmp_path):
    s = Settings.load(tmp_path)
    assert default_model(s, "gemini-cli", "generate") == "" and default_model(s, "codex-cli", "debate") == ""
    s.env["ONION_GEMINI_CLI_STRONG_MODEL"] = "gemini-3-pro"
    assert default_model(s, "gemini-cli", "debate") == "gemini-3-pro"
    assert default_model(s, "gemini-cli", "generate") == ""


def test_a_signed_out_plan_cli_stops_the_night_with_the_login_command(tmp_path, monkeypatch):
    from peel.providers.base import ProviderFatal
    from peel.providers.cli import GeminiCLIProvider

    _fake_gemini(tmp_path, monkeypatch, json.dumps({"error": {"type": "Error", "message": "Invalid auth method selected.", "code": 41}}))
    with pytest.raises(ProviderFatal, match="run `gemini` once"):
        asyncio.run(GeminiCLIProvider("").complete(LLMRequest(role="debate", system="S", prompt="p")))


def test_openai_provider_asks_for_json_and_reads_usage():
    from peel.providers.http import OpenAIProvider

    seen = {}

    def handler(req):
        seen["auth"] = req.headers["authorization"]
        seen.update(json.loads(req.content))
        return httpx.Response(200, json={"model": "gpt-5-mini-2026", "choices": [{"message": {"content": "{\"a\": 1}"}}],
                                          "usage": {"prompt_tokens": 7, "completion_tokens": 3}})

    p = OpenAIProvider("gpt-5-mini", httpx.AsyncClient(transport=httpx.MockTransport(handler)), "sk-x")
    r = asyncio.run(p.complete(LLMRequest("generate", "sys", "p")))
    assert seen["auth"] == "Bearer sk-x" and seen["response_format"] == {"type": "json_object"}
    assert "JSON" in seen["messages"][0]["content"]
    assert (r.text, r.model, r.input_tokens, r.output_tokens, r.billing) == ('{"a": 1}', "gpt-5-mini-2026", 7, 3, "metered")


def test_openai_needs_a_key():
    from peel.providers.http import OpenAIProvider

    with pytest.raises(ProviderError):
        OpenAIProvider("gpt-5-mini", httpx.AsyncClient(), "")


def test_openalex_rebuilds_abstracts_and_prefers_arxiv_ids():
    from peel.literature.sources import parse_openalex

    body = json.dumps({"results": [
        {"id": "https://openalex.org/W1", "title": "A  paper", "publication_year": 2025, "doi": "https://doi.org/10.1/x",
         "abstract_inverted_index": {"world": [1], "hello": [0]}, "authorships": [{"author": {"display_name": "Ada"}}],
         "locations": [{"landing_page_url": "https://arxiv.org/abs/2409.14507v2"}]},
        {"id": "https://openalex.org/W2", "title": "No arXiv", "doi": "https://doi.org/10.2/y",
         "abstract_inverted_index": {"text": [0]}, "authorships": [], "locations": []},
        {"id": "https://openalex.org/W3", "title": "No abstract", "abstract_inverted_index": None},
    ]})
    a, b = parse_openalex(body)
    assert (a.pid, a.url, a.abstract, a.title, a.authors) == ("arXiv:2409.14507", "https://arxiv.org/abs/2409.14507", "hello world", "A paper", ["Ada"])
    assert (b.pid, b.url) == ("OA:W2", "https://doi.org/10.2/y")
