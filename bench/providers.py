"""Provider shims used only by the benchmark.

The pipeline's own providers are left untouched. The benchmark swaps in a
Messages API provider that never sends `temperature` (current Haiku rejects
it) and sets a fixed effort, so every variant runs the same model the same
way. Calls are retried on 429/5xx with jittered backoff.
"""

from __future__ import annotations

import asyncio
import os
import random

import httpx

import peel.llm as peel_llm
from peel.providers.base import LLMRequest, LLMResponse, ProviderError

MODEL = "claude-haiku-5-5"
EFFORT = "low"
TIMEOUT = httpx.Timeout(180.0, connect=15.0)


def anthropic_key() -> str:
    for k in ("ANTHROPIC_API_KEY", "Claude_api_key", "CLAUDE_API_KEY"):
        if os.environ.get(k):
            return os.environ[k]
    raise RuntimeError("no Anthropic key in the environment")


def openrouter_key() -> str:
    for k in ("OPENROUTER_API_KEY", "Openrouter_api_key"):
        if os.environ.get(k):
            return os.environ[k]
    return ""


async def messages(client: httpx.AsyncClient, model: str, system: str, prompt: str, max_tokens: int,
                   effort: str = EFFORT, tries: int = 8) -> dict:
    body = {"model": model, "max_tokens": max_tokens, "system": system,
            "messages": [{"role": "user", "content": prompt}], "output_config": {"effort": effort}}
    headers = {"x-api-key": anthropic_key(), "anthropic-version": "2023-06-01"}
    for attempt in range(tries):
        try:
            r = await client.post("https://api.anthropic.com/v1/messages", json=body, headers=headers, timeout=TIMEOUT)
        except httpx.HTTPError as e:
            err = e
        else:
            if r.status_code == 200:
                return r.json()
            if r.status_code not in (408, 409, 429, 500, 502, 503, 504, 529):
                raise ProviderError(f"anthropic {r.status_code}: {r.text[:300]}")
            err = ProviderError(f"anthropic {r.status_code}")
            ra = r.headers.get("retry-after")
            if ra and ra.replace(".", "").isdigit():
                await asyncio.sleep(min(60.0, float(ra)) + random.random())
                continue
        await asyncio.sleep(min(60.0, 2 ** attempt) * (0.5 + random.random()))
    raise ProviderError(f"anthropic failed after {tries} tries: {err}")


def text_of(data: dict) -> str:
    if data.get("stop_reason") == "refusal":
        raise ProviderError("refusal")
    return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")


class BenchAnthropic:
    name = "anthropic"
    billing = "metered"

    def __init__(self, model: str, client: httpx.AsyncClient):
        self.model = model or MODEL
        self.client = client

    async def complete(self, req: LLMRequest) -> LLMResponse:
        system = req.system + ("\nRespond with a single JSON object and nothing else." if req.json else "")
        data = await messages(self.client, self.model, system, req.prompt, req.max_tokens)
        u = data.get("usage", {})
        inp = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)
        return LLMResponse(text_of(data), self.name, self.model, self.billing, inp, u.get("output_tokens", 0))


def install() -> None:
    """Route the pipeline's `anthropic` provider to BenchAnthropic."""
    orig = peel_llm.make_provider

    def make(name, model, settings, client, procs, on_retry):
        if name == "anthropic":
            return BenchAnthropic(model, client)
        return orig(name, model, settings, client, procs, on_retry)

    peel_llm.make_provider = make
