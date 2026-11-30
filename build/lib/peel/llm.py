"""Gateway between agents and providers.

Every LLM and HTTP call goes through here, so this is the single place
that does routing, cassette record/replay, the SQLite cache, the cost
meter, backoff, canary scanning, taint marking and tracing.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

import httpx

from .cache import ResponseCache
from .cassette import Cassette, CassetteMiss, request_key
from .config import ALL_ROLES, Settings
from .cost import CostMeter
from .providers.base import LLMRequest, LLMResponse, ProviderError, raise_for, with_backoff
from .safety.canary import Canaries, CanaryTripped
from .safety.killswitch import KillSwitch
from .safety.taint import Tainted, safe_url, taint
from .trace import Tracer

CONCURRENCY = {"ollama": 1, "claude-cli": 3, "codex-cli": 2, "gemini-cli": 2, "gemini": 2, "openrouter": 2, "anthropic": 4, "openai": 3, "replay": 8}


# OpenRouter's free roster changes often (llama-3.3-70b:free was withdrawn).
# A comma-separated list is sent as OpenRouter's `models` fallback chain, so
# one model being rate-limited or retired doesn't stop the night.
OPENROUTER_FREE_DEFAULT = ",".join([
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "nvidia/nemotron-3.5-super-vl:free",
    "baidu/ernie-5.5-flash-preview:free",
])


def default_model(settings: Settings, provider: str, role: str) -> str:
    strong = role in ("reflect", "debate", "metareview", "already_done")
    g = settings.get
    return {
        "ollama": g("ONION_OLLAMA_MODEL", "qwen2.5:7b-instruct"),
        "gemini": g("ONION_GEMINI_MODEL", "gemini-2.5-flash"),
        "openrouter": g("ONION_OPENROUTER_MODEL", OPENROUTER_FREE_DEFAULT),
        # Haiku by default: one Opus call can use most of the ₹5 nightly cap.
        "anthropic": (g("ONION_ANTHROPIC_STRONG_MODEL") or g("ONION_ANTHROPIC_MODEL", "claude-haiku-5-5")) if strong else g("ONION_ANTHROPIC_MODEL", "claude-haiku-5-5"),
        "claude-cli": g("ONION_CLAUDE_CLI_STRONG_MODEL", "claude-sonnet-5-5") if strong else g("ONION_CLAUDE_CLI_MODEL", "claude-haiku-5-5"),
        "openai": g("ONION_OPENAI_STRONG_MODEL") or g("ONION_OPENAI_MODEL", "gpt-5-mini") if strong else g("ONION_OPENAI_MODEL", "gpt-5-mini"),
        "codex-cli": g("ONION_CODEX_CLI_MODEL", ""),
        # empty lets the CLI pick the plan's default model
        "gemini-cli": g("ONION_GEMINI_CLI_STRONG_MODEL") or g("ONION_GEMINI_CLI_MODEL", "") if strong else g("ONION_GEMINI_CLI_MODEL", ""),
    }.get(provider, "")


def make_provider(name: str, model: str, settings: Settings, client: httpx.AsyncClient, procs: set, on_retry):
    from .providers import cli, http

    if name == "ollama":
        return http.OllamaProvider(model, client, settings.get("OLLAMA_HOST", "http://127.0.0.1:11434"), on_retry)
    if name == "gemini":
        return http.GeminiProvider(model, client, settings.get("GEMINI_API_KEY"), on_retry)
    if name == "openrouter":
        return http.OpenRouterProvider(model, client, settings.get("OPENROUTER_API_KEY"), on_retry,
                                       reasoning=settings.get("ONION_OPENROUTER_REASONING", "off").lower() in ("on", "1", "true"))
    if name == "anthropic":
        return http.AnthropicProvider(model, client, settings.get("ANTHROPIC_API_KEY"), on_retry,
                                      browser=settings.get("ONION_BROWSER", "") == "1")
    if name == "openai":
        return http.OpenAIProvider(model, client, settings.get("OPENAI_API_KEY"), on_retry)
    if name == "claude-cli":
        return cli.ClaudeCLIProvider(model, procs)
    if name == "codex-cli":
        return cli.CodexCLIProvider(model, procs)
    if name == "gemini-cli":
        return cli.GeminiCLIProvider(model, procs)
    if name == "scripted":  # tests only
        from .devtools import ScriptedProvider

        return ScriptedProvider(model or "scripted-1")
    raise ProviderError(f"unknown provider {name!r}")


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.M)


def parse_json(text: str) -> Any:
    t = _FENCE.sub("", str(text).strip())
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    # first balanced {...} or [...]
    for open_c, close_c in (("{", "}"), ("[", "]")):
        start = t.find(open_c)
        while start != -1:
            depth, in_str, esc = 0, False, False
            for i in range(start, len(t)):
                c = t[i]
                if in_str:
                    esc = (c == "\\") and not esc
                    if c == '"' and not esc:
                        in_str = False
                    continue
                if c == '"':
                    in_str = True
                elif c == open_c:
                    depth += 1
                elif c == close_c:
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(t[start : i + 1])
                        except json.JSONDecodeError:
                            break
            start = t.find(open_c, start + 1)
    raise ValueError("no JSON object found")


class Gateway:
    def __init__(
        self,
        settings: Settings,
        mode: str,  # replay | record | live
        cassette: Cassette,
        tracer: Tracer,
        meter: CostMeter,
        canaries: Canaries,
        kill: KillSwitch,
        cache: ResponseCache | None = None,
    ):
        self.s = settings
        self.mode = mode
        self.cassette = cassette
        self.trace = tracer
        self.meter = meter
        self.canaries = canaries
        self.kill = kill
        self.cache = cache or ResponseCache(None)
        self.client = httpx.AsyncClient(follow_redirects=False)
        self._providers: dict[str, Any] = {}
        self._sems: dict[str, asyncio.Semaphore] = {}
        self._last_call: dict[str, float] = {}
        self.routing = self._routing()
        self.fallback = self._fallback_routing()
        self.down: set[str] = set()  # providers that failed hard this night
        self.failures: list[dict] = []
        self.pace = 0.0  # seconds per replayed call (onion replay --pace)

    # ------------------------------------------------------------- routing
    def _routing(self) -> dict[str, dict]:
        if self.mode == "replay":
            r = self.cassette.meta.get("routing")
            if not r:
                raise RuntimeError("cassette has no routing metadata")
            return r
        out = {}
        for role in sorted(ALL_ROLES):
            p = self.s.provider_for(role)
            if p == "replay":
                raise RuntimeError("ONION_PROVIDER=replay can't be used for a live run; use `onion replay`")
            out[role] = {"provider": p, "model": default_model(self.s, p, role)}
        return out

    def _provider(self, name: str, model: str):
        key = f"{name}:{model}"
        if key not in self._providers:
            self._providers[key] = make_provider(name, model, self.s, self.client, self.kill.procs, self._on_retry)
        return self._providers[key]

    def _sem(self, name: str) -> asyncio.Semaphore:
        if name not in self._sems:
            self._sems[name] = asyncio.Semaphore(CONCURRENCY.get(name, 2))
        return self._sems[name]

    def _on_retry(self, attempt: int, delay: float, err: Exception) -> None:
        self.trace.emit("net.retry", attempt=attempt, delay_s=round(delay, 2), error=str(err)[:200])

    # ----------------------------------------------------------------- LLM
    def _fallback_routing(self) -> dict[str, dict]:
        """Where each role goes if its provider goes down mid-night (ONION_FALLBACK_PROVIDER)."""
        if self.mode == "replay":
            return self.cassette.meta.get("fallback_routing") or {}
        fb = self.s.get("ONION_FALLBACK_PROVIDER")
        if not fb or fb == "replay":
            return {}
        return {role: {"provider": fb, "model": default_model(self.s, fb, role)}
                for role in sorted(ALL_ROLES) if self.routing[role]["provider"] != fb}

    def _route(self, role: str) -> dict:
        r = self.routing[role]
        if r["provider"] in self.down and role in self.fallback:
            return self.fallback[role]
        return r

    def _mark_down(self, provider: str, err: Exception) -> bool:
        """Send the rest of the night's calls for this provider to the fallback.
        Returns False when there is nowhere to fall back to."""
        if not any(self.routing[r]["provider"] == provider for r in self.fallback):
            return False
        if provider not in self.down:
            self.down.add(provider)
            to = sorted({f["provider"] for r, f in self.fallback.items() if self.routing[r]["provider"] == provider})
            self.trace.emit("provider.fallback", provider=provider, to=to, error=str(err)[:200])
        return True

    async def ask(self, role: str, system: str, prompt: str, *, max_tokens: int = 1200,
                  temperature: float = 0.7, json_mode: bool = True, step: str = "") -> Tainted:
        self.kill.check()
        req = LLMRequest(role, system + "\n\n" + self.canaries.system_block(), prompt, max_tokens, temperature, json_mode)
        t0 = time.perf_counter()
        source = "replay"
        route = self._route(role)
        self.trace.emit("agent.start", role=role, step=step, model=route["model"])
        if self.mode == "replay":
            key_req = {"provider": route["provider"], "model": route["model"], **req.key_fields()}
            key = request_key("llm", key_req)
            if self.pace:  # watchable replay: deterministic per-call delay, staggered by request key
                await asyncio.sleep(self.pace * (0.5 + int(key[:4], 16) % 100 / 100))
                self.kill.check()
            try:
                rec = self.cassette.lookup("llm", key_req)
            except CassetteMiss:
                if role not in self.fallback:  # the recording fell back for this call?
                    raise
                key_req = {**key_req, "provider": self.fallback[role]["provider"], "model": self.fallback[role]["model"]}
                key = request_key("llm", key_req)
                rec = self.cassette.lookup("llm", key_req)
            resp = LLMResponse.from_record(rec)
            self.meter.add(resp.provider, resp.model, "replay", resp.input_tokens, resp.output_tokens,
                           notional_usd=rec.get("notional_usd") or 0.0)
        else:
            while True:
                route = self._route(role)
                key_req = {"provider": route["provider"], "model": route["model"], **req.key_fields()}
                key = request_key("llm", key_req)
                cached = self.cache.get(key)
                if cached:
                    resp, source = LLMResponse.from_record(cached), "cache"
                    self.meter.add(resp.provider, resp.model, "cache", resp.input_tokens, resp.output_tokens, notional_usd=0.0)
                    break
                try:
                    prov = self._provider(route["provider"], route["model"])
                    async with self._sem(route["provider"]):
                        # reserve inside the semaphore: only calls about to be sent hold budget
                        held = self.meter.preflight(prov.billing, prov.model, len(req.system) + len(req.prompt),
                                                    max_tokens + getattr(prov, "extra_tokens", 0))
                        try:
                            self.kill.check()
                            resp = await with_backoff(lambda: prov.complete(req), on_retry=self._on_retry)
                        finally:
                            self.meter.release(held)
                except (ProviderError, httpx.TransportError) as e:
                    # retries are spent (or the key/model is refused): try the fallback provider
                    if route is self.routing[role] and self._mark_down(route["provider"], e):
                        continue
                    raise
                source = "live"
                self.meter.add(resp.provider, resp.model, resp.billing, resp.input_tokens, resp.output_tokens, resp.notional_usd)
                if resp.text.strip():  # never cache an empty answer; a rerun should ask again
                    self.cache.put(key, "llm", resp.to_record())
                break
            self.cassette.record("llm", key_req, resp.to_record())
        try:
            self.canaries.check(resp.text, f"llm:{role}")
        except CanaryTripped as e:
            self.trace.emit("safety.canary_tripped", where=e.where, role=role, step=step)
            self.kill.trip(f"canary tripped in {e.where}", by="canary")
            raise
        ms = round((time.perf_counter() - t0) * 1000)
        self.trace.emit(
            "llm.call", role=role, step=step, provider=resp.provider, model=resp.model, source=source,
            in_tokens=resp.input_tokens, out_tokens=resp.output_tokens, ms=ms if source == "live" else 0,
            key=key[:12], preview=resp.text[:160],
        )
        return taint(resp.text, f"llm:{role}")

    async def ask_json(self, role: str, system: str, prompt: str, *, step: str = "", **kw) -> Any:
        text = await self.ask(role, system, prompt, step=step, **kw)
        try:
            return parse_json(text)
        except ValueError:
            self.trace.emit("llm.bad_json", role=role, step=step, preview=text[:200])
            text = await self.ask(role, system, prompt + "\n\nYour previous reply was not valid JSON. Reply with the JSON object only.", step=step + ":repair", **kw)
            return parse_json(text)

    # ---------------------------------------------------------------- HTTP
    async def http_get(self, endpoint: str, params: dict, *, headers: dict | None = None,
                       min_interval_s: float = 0.0, step: str = "") -> dict:
        """GET a fixed endpoint. Returns {"status", "text"}; text is tainted."""
        self.kill.check()
        url = safe_url(endpoint, params=params)
        key_req = {"endpoint": endpoint, "params": params}
        if self.mode == "replay":
            resp = self.cassette.lookup("http", key_req)
            source = "replay"
        else:
            key = request_key("http", key_req)
            resp = self.cache.get(key)
            source = "cache"
            if resp is None:
                source = "live"
                last = self._last_call.get(endpoint, 0.0)
                wait = min_interval_s - (time.monotonic() - last)
                if wait > 0:
                    await asyncio.sleep(wait)

                async def go():
                    r = await self.client.get(url, headers=headers or {}, timeout=30.0)
                    raise_for(r, endpoint)
                    return {"status": r.status_code, "text": r.text}

                try:
                    resp = await with_backoff(go, tries=4, on_retry=self._on_retry)
                except (httpx.HTTPError, ProviderError) as e:
                    resp = {"status": 0, "text": "", "error": f"{type(e).__name__}: {e}"[:300]}
                self._last_call[endpoint] = time.monotonic()
                if resp.get("status") == 200:
                    self.cache.put(key, "http", resp)
            self.cassette.record("http", key_req, resp)
        self.trace.emit("http.get", endpoint=endpoint, params=params, status=resp.get("status"),
                        source=source, bytes=len(resp.get("text", "")), error=resp.get("error"), step=step)
        out = dict(resp)
        out["text"] = taint(resp.get("text", ""), endpoint)
        return out

    async def aclose(self) -> None:
        await self.client.aclose()
