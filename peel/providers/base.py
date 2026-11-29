"""The one thin LLM interface every backend implements."""

from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Protocol

import httpx


@dataclass
class LLMRequest:
    role: str
    system: str
    prompt: str
    max_tokens: int = 1200
    temperature: float = 0.7
    json: bool = True

    def key_fields(self) -> dict:
        return {
            "role": self.role,
            "system": self.system,
            "prompt": self.prompt,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "json": self.json,
        }


@dataclass
class LLMResponse:
    text: str
    provider: str
    model: str
    billing: str  # metered | subscription | local | free
    input_tokens: int = 0
    output_tokens: int = 0
    notional_usd: float | None = None
    estimated_tokens: bool = False
    extra: dict = field(default_factory=dict)

    def to_record(self) -> dict:
        return {
            "text": self.text,
            "provider": self.provider,
            "model": self.model,
            "billing": self.billing,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "notional_usd": self.notional_usd,
            "estimated_tokens": self.estimated_tokens,
        }

    @classmethod
    def from_record(cls, r: dict) -> "LLMResponse":
        return cls(**{k: r.get(k) for k in ("text", "provider", "model", "billing", "input_tokens", "output_tokens", "notional_usd", "estimated_tokens")})


class LLMProvider(Protocol):
    name: str
    model: str
    billing: str

    async def complete(self, req: LLMRequest) -> LLMResponse: ...


class ProviderError(RuntimeError):
    def __init__(self, msg: str, retryable: bool = False, retry_after: float | None = None):
        super().__init__(msg)
        self.retryable = retryable
        self.retry_after = retry_after


class ProviderFatal(ProviderError):
    """The provider will refuse every call: bad key, no credit, unknown model.
    Stops the night at once instead of failing each agent in turn."""


FATAL_STATUS = {401: "the API key was rejected", 402: "the account has no credit",
                403: "the key isn't allowed to use this model", 404: "the model isn't available"}


def raise_for(resp: httpx.Response, who: str) -> None:
    if resp.status_code < 400:
        return
    ra = resp.headers.get("retry-after")
    retry_after = float(ra) if ra and ra.replace(".", "").isdigit() else None
    if resp.status_code in FATAL_STATUS:
        raise ProviderFatal(f"{who}: {FATAL_STATUS[resp.status_code]} (HTTP {resp.status_code}: {resp.text[:160]})")
    retryable = resp.status_code in (408, 409, 425, 429) or resp.status_code >= 500
    raise ProviderError(f"{who} HTTP {resp.status_code}: {resp.text[:200]}", retryable, retry_after)


async def with_backoff(
    fn: Callable[[], Awaitable],
    *,
    tries: int = 5,
    base: float = 1.0,
    cap: float = 30.0,
    on_retry: Callable[[int, float, Exception], None] | None = None,
    rng: random.Random | None = None,
):
    """Exponential backoff with jitter; honours Retry-After. The jitter is
    unseeded on purpose: parallel calls that fail together must not retry
    together (a shared seed made every agent retry in lockstep)."""
    rng = rng or random.Random()
    for attempt in range(1, tries + 1):
        try:
            return await fn()
        except (httpx.TransportError, ProviderError) as e:
            retryable = isinstance(e, httpx.TransportError) or getattr(e, "retryable", False)
            if not retryable or attempt == tries:
                raise
            delay = getattr(e, "retry_after", None) or min(cap, base * 2 ** (attempt - 1)) * (0.5 + rng.random() / 2)
            if on_retry:
                on_retry(attempt, delay, e)
            await asyncio.sleep(delay)
