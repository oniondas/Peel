"""HTTP providers: ollama (local), gemini, openrouter, anthropic, openai.

Notes on terms and limits (check the current pages before long runs):
- Ollama: local, no limits beyond your hardware.
- Gemini API free tier: low per-minute and per-day request caps per model;
  free-tier prompts may be used by Google to improve products. Don't send
  anything confidential on the free tier.
- OpenRouter ":free" models: small per-minute and per-day caps; the
  upstream provider's terms apply and some log prompts.
- Anthropic API: metered per token; automated use is allowed under the
  commercial terms; rate limits depend on your usage tier.
- OpenAI API: metered per token on an API key (a ChatGPT plan is separate;
  use the codex-cli provider for that).
"""

from __future__ import annotations

import httpx

from ..safety.taint import Trusted, safe_url
from .base import LLMRequest, LLMResponse, ProviderError, raise_for

TIMEOUT = httpx.Timeout(180.0, connect=15.0)


class _HTTPProvider:
    name = "http"
    billing = "free"

    def __init__(self, model: str, client: httpx.AsyncClient, on_retry=None):
        self.model = Trusted(model)
        self.client = client
        self.on_retry = on_retry

    async def _post(self, url: str, body: dict, headers: dict) -> dict:
        # No retry loop here: the gateway retries every provider call once, at
        # one level (nesting both made a single bad call retry 25 times).
        r = await self.client.post(url, json=body, headers=headers, timeout=TIMEOUT)
        raise_for(r, self.name)
        return r.json()


class OllamaProvider(_HTTPProvider):
    name = "ollama"
    billing = "local"

    def __init__(self, model, client, host: str, on_retry=None):
        super().__init__(model, client, on_retry)
        self.host = Trusted(host.rstrip("/"))

    async def complete(self, req: LLMRequest) -> LLMResponse:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": req.system}, {"role": "user", "content": req.prompt}],
            "stream": False,
            "options": {"temperature": req.temperature, "num_predict": req.max_tokens, "seed": 7},
        }
        if req.json:
            body["format"] = "json"
        data = await self._post(safe_url("ollama.chat", fmt={"OLLAMA_HOST": self.host}), body, {})
        return LLMResponse(
            text=data.get("message", {}).get("content", ""),
            provider=self.name,
            model=self.model,
            billing=self.billing,
            input_tokens=data.get("prompt_eval_count", 0),
            output_tokens=data.get("eval_count", 0),
        )


class GeminiProvider(_HTTPProvider):
    name = "gemini"
    billing = "free"

    def __init__(self, model, client, api_key: str, on_retry=None):
        super().__init__(model, client, on_retry)
        if not api_key:
            raise ProviderError("GEMINI_API_KEY is not set")
        self.api_key = api_key

    async def complete(self, req: LLMRequest) -> LLMResponse:
        body = {
            "systemInstruction": {"parts": [{"text": req.system}]},
            "contents": [{"role": "user", "parts": [{"text": req.prompt}]}],
            "generationConfig": {"temperature": req.temperature, "maxOutputTokens": req.max_tokens},
        }
        if req.json:
            body["generationConfig"]["responseMimeType"] = "application/json"
        url = safe_url("gemini.generate", fmt={"model": self.model})
        data = await self._post(url, body, {"x-goog-api-key": self.api_key})
        try:
            text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
        except (KeyError, IndexError):
            raise ProviderError(f"gemini returned no text: {str(data)[:200]}")
        usage = data.get("usageMetadata", {})
        return LLMResponse(text, self.name, self.model, self.billing, usage.get("promptTokenCount", 0), usage.get("candidatesTokenCount", 0))


class OpenRouterProvider(_HTTPProvider):
    name = "openrouter"

    def __init__(self, model, client, api_key: str, on_retry=None, reasoning: bool = False):
        super().__init__(model, client, on_retry)
        if not api_key:
            raise ProviderError("OPENROUTER_API_KEY is not set")
        self.reasoning = reasoning
        self.api_key = api_key
        self.models = [m.strip() for m in model.split(",") if m.strip()]
        # Free only if every model in the fallback chain is free.
        self.billing = "free" if all(m.endswith(":free") for m in self.models) else "metered"

    async def complete(self, req: LLMRequest) -> LLMResponse:
        body = {
            "model": self.models[0],
            "messages": [{"role": "system", "content": req.system}, {"role": "user", "content": req.prompt}],
            "temperature": req.temperature,
            "max_tokens": req.max_tokens,
        }
        if not self.reasoning:
            # Free reasoning models (Nemotron) otherwise spend the whole
            # max_tokens thinking and return empty content.
            body["reasoning"] = {"enabled": False}
        if len(self.models) > 1:
            body["models"] = self.models[1:]  # OpenRouter tries these if the first errors
        if req.json:
            body["response_format"] = {"type": "json_object"}
        data = await self._post(safe_url("openrouter.chat"), body, {"Authorization": f"Bearer {self.api_key}", "X-Title": "Peel"})
        if data.get("error"):  # OpenRouter can answer 200 with an upstream error
            err = data["error"]
            code = err.get("code") if isinstance(err, dict) else None
            raise ProviderError(f"openrouter: {str(err)[:200]}", retryable=code in (429, 502, 503))
        choices = data.get("choices") or []
        if not choices:
            raise ProviderError(f"openrouter returned no choices: {str(data)[:200]}", retryable=True)
        usage = data.get("usage") or {}
        text = choices[0].get("message", {}).get("content") or ""
        served = data.get("model") or self.models[0]
        cost = usage.get("cost")
        return LLMResponse(text, self.name, served, self.billing, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0),
                           notional_usd=float(cost) if cost is not None else None)


class AnthropicProvider(_HTTPProvider):
    """Raw Messages API over httpx, kept consistent with the other
    providers (one client, one backoff path, one cost meter)."""

    name = "anthropic"
    billing = "metered"
    # Current models think by default and thinking counts toward max_tokens,
    # so give each call room to think on top of the answer Peel asked for.
    extra_tokens = 1536

    def __init__(self, model, client, api_key: str, on_retry=None, browser: bool = False):
        super().__init__(model, client, on_retry)
        if not api_key:
            raise ProviderError("ANTHROPIC_API_KEY is not set")
        self.api_key = api_key
        self.browser = browser  # running in the visitor's browser (the hosted site)

    async def complete(self, req: LLMRequest) -> LLMResponse:
        system = req.system + ("\nRespond with a single JSON object and nothing else." if req.json else "")
        body = {
            "model": self.model,
            "max_tokens": req.max_tokens + self.extra_tokens,
            "system": system,
            "messages": [{"role": "user", "content": req.prompt}],
            "output_config": {"effort": "low"},
        }
        headers = {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}
        if self.browser:
            headers["anthropic-dangerous-direct-browser-access"] = "true"
        data = await self._post(safe_url("anthropic.messages"), body, headers)
        if data.get("stop_reason") == "refusal":
            raise ProviderError("anthropic refused the request")
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        u = data.get("usage", {})
        inp = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)
        return LLMResponse(text, self.name, self.model, self.billing, inp, u.get("output_tokens", 0))


class OpenAIProvider(_HTTPProvider):
    """OpenAI Chat Completions with an API key."""

    name = "openai"
    billing = "metered"

    def __init__(self, model, client, api_key: str, on_retry=None):
        super().__init__(model, client, on_retry)
        if not api_key:
            raise ProviderError("OPENAI_API_KEY is not set")
        self.api_key = api_key

    async def complete(self, req: LLMRequest) -> LLMResponse:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": req.system + ("\nRespond with a single JSON object and nothing else." if req.json else "")},
                         {"role": "user", "content": req.prompt}],
            # reasoning models count thinking against this limit
            "max_completion_tokens": req.max_tokens + 2048,
        }
        if req.json:
            body["response_format"] = {"type": "json_object"}
        data = await self._post(safe_url("openai.chat"), body, {"Authorization": f"Bearer {self.api_key}"})
        choices = data.get("choices") or []
        if not choices:
            raise ProviderError(f"openai returned no choices: {str(data)[:200]}", retryable=True)
        u = data.get("usage") or {}
        return LLMResponse(choices[0].get("message", {}).get("content") or "", self.name, data.get("model") or self.model,
                           self.billing, u.get("prompt_tokens", 0), u.get("completion_tokens", 0))
