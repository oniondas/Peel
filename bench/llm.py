"""Small async LLM client for the benchmark's own calls (judges, probes),
with a spend ledger. Pipeline calls are metered by the pipeline itself."""

from __future__ import annotations

import asyncio
import json
import random
import time
from pathlib import Path

import httpx

from peel.llm import parse_json
from . import providers

PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.00, 10.00)}
LEDGER = Path("bench/out/ledger.jsonl")
OR_JUDGES = ["nvidia/nemotron-3-ultra-550b-a55b:free", "google/gemma-4-31b-it:free", "nvidia/nemotron-3.5-super-vl:free"]


class Client:
    def __init__(self, purpose: str, concurrency: int = 8):
        self.purpose = purpose
        self.http = httpx.AsyncClient()
        self.sem = asyncio.Semaphore(concurrency)
        self.or_sem = asyncio.Semaphore(1)
        LEDGER.parent.mkdir(parents=True, exist_ok=True)

    def _log(self, model, inp, out, ms):
        pin, pout = PRICES.get(model, (0.0, 0.0))
        with LEDGER.open("a") as f:
            f.write(json.dumps({"t": time.time(), "purpose": self.purpose, "model": model, "in": inp, "out": out,
                                "usd": (inp * pin + out * pout) / 1e6, "ms": ms}) + "\n")

    async def claude(self, model: str, system: str, prompt: str, max_tokens: int = 1200, effort: str = "low") -> dict:
        async with self.sem:
            t0 = time.perf_counter()
            data = await providers.messages(self.http, model, system + "\nRespond with a single JSON object and nothing else.",
                                            prompt, max_tokens, effort=effort)
            u = data.get("usage", {})
            self._log(model, u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0),
                      u.get("output_tokens", 0), round((time.perf_counter() - t0) * 1000))
            return parse_json(providers.text_of(data))

    async def openrouter(self, system: str, prompt: str, max_tokens: int = 1200, tries: int = 10) -> tuple[dict, str]:
        """A free model from a different family. Slow and rate-limited: one at a time."""
        key = providers.openrouter_key()
        async with self.or_sem:
            for attempt in range(tries):
                model = OR_JUDGES[attempt % len(OR_JUDGES)]
                try:
                    r = await self.http.post("https://openrouter.ai/api/v1/chat/completions", timeout=180, headers={"Authorization": f"Bearer {key}"},
                                             json={"model": model, "max_tokens": max_tokens,
                                                   "messages": [{"role": "system", "content": system + "\nRespond with a single JSON object and nothing else."},
                                                                {"role": "user", "content": prompt}]})
                    d = r.json()
                    if r.status_code == 200 and d.get("choices"):
                        txt = d["choices"][0]["message"].get("content") or ""
                        self._log(model, d.get("usage", {}).get("prompt_tokens", 0), d.get("usage", {}).get("completion_tokens", 0), 0)
                        return parse_json(txt), model
                except (httpx.HTTPError, ValueError, KeyError):
                    pass
                await asyncio.sleep(min(30, 3 * (attempt + 1)) + random.random())
            raise RuntimeError("openrouter judges unavailable")

    async def aclose(self):
        await self.http.aclose()


def spend(purpose: str | None = None) -> float:
    if not LEDGER.exists():
        return 0.0
    rows = [json.loads(l) for l in LEDGER.read_text().splitlines() if l.strip()]
    return sum(r["usd"] for r in rows if purpose is None or r["purpose"] == purpose)
