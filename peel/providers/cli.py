"""Subscription CLIs driven headless: Claude Code (`claude -p`) and Codex
(`codex exec`). Text only:

- claude: `--tools ""` disables every built-in tool, `--strict-mcp-config`
  loads no MCP servers, `--no-session-persistence` keeps nothing on disk.
- codex: `--sandbox read-only` in an empty temp directory, and the prompt
  tells it not to run commands. Codex has no switch that removes its shell
  tool entirely; see SAFETY.md for this limit.

The prompt always goes through stdin, never argv, and argv is checked by
the taint guard. Usage counts against your subscription, not the rupee
cap; the cost meter shows the notional API-equivalent price.

Terms: both CLIs are licensed for your own use on your own subscription.
Running them unattended overnight is personal automation; don't share the
account or resell output. Subscription plans have rolling usage windows,
and heavy nights can hit them; Peel backs off and the brief notes it.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
from pathlib import Path

from ..cost import estimate_tokens, price_for
from ..safety.taint import Trusted, safe_argv
from .base import LLMRequest, LLMResponse, ProviderError

JSON_HINT = "\n\nReturn only one JSON object. No prose before or after it, no code fences."


class _CLIProvider:
    billing = "subscription"
    timeout_s = 300

    def __init__(self, model: str, procs: set | None = None):
        self.model = Trusted(model or "")
        self.procs = procs if procs is not None else set()

    async def _run(self, argv: list[str], stdin: str, cwd: str | None = None) -> tuple[str, str]:
        argv = safe_argv(argv)
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
        )
        self.procs.add(proc)
        try:
            out, err = await asyncio.wait_for(proc.communicate(stdin.encode("utf-8")), self.timeout_s)
        except asyncio.CancelledError:
            if proc.returncode is None:
                proc.kill()
            raise
        except asyncio.TimeoutError:
            proc.kill()
            raise ProviderError(f"{self.name} timed out after {self.timeout_s}s", retryable=True)
        finally:
            self.procs.discard(proc)
        if proc.returncode != 0:
            msg = err.decode("utf-8", "replace")[-300:] or out.decode("utf-8", "replace")[-300:]
            retry = any(s in msg.lower() for s in ("rate", "overloaded", "429", "timeout", "529"))
            raise ProviderError(f"{self.name} exited {proc.returncode}: {msg}", retryable=retry)
        return out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


class ClaudeCLIProvider(_CLIProvider):
    name = "claude-cli"

    def __init__(self, model: str, procs=None):
        super().__init__(model or "claude-haiku-5-5", procs)
        exe = shutil.which("claude")
        if not exe:
            raise ProviderError("`claude` CLI not found on PATH")
        self.exe = Trusted(exe)

    async def complete(self, req: LLMRequest) -> LLMResponse:
        system = Trusted(req.system + (JSON_HINT if req.json else ""))
        argv = [
            self.exe, "-p",
            "--model", self.model,
            "--tools", "",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--output-format", "json",
            "--system-prompt", system,
        ]
        with tempfile.TemporaryDirectory(prefix="peel-cli-") as cwd:
            out, _ = await self._run(argv, req.prompt, cwd=cwd)
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            raise ProviderError(f"claude-cli returned non-JSON: {out[:200]}", retryable=True)
        if data.get("is_error"):
            raise ProviderError(f"claude-cli error: {str(data.get('result'))[:200]}", retryable=True)
        u = data.get("usage", {})
        inp = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)
        return LLMResponse(
            text=data.get("result", ""),
            provider=self.name,
            model=self.model,
            billing=self.billing,
            input_tokens=inp,
            output_tokens=u.get("output_tokens", 0),
            notional_usd=data.get("total_cost_usd"),
        )


class CodexCLIProvider(_CLIProvider):
    name = "codex-cli"

    def __init__(self, model: str, procs=None):
        super().__init__(model, procs)
        exe = shutil.which("codex")
        if not exe:
            raise ProviderError("`codex` CLI not found on PATH")
        self.exe = Trusted(exe)

    async def complete(self, req: LLMRequest) -> LLMResponse:
        preamble = (
            "You are being used as a plain text model. Do not run commands, read files or browse. "
            "Answer only from the text below.\n\n"
        )
        stdin = preamble + req.system + (JSON_HINT if req.json else "") + "\n\n---\n\n" + req.prompt
        with tempfile.TemporaryDirectory(prefix="peel-codex-") as cwd:
            last = Path(cwd) / "last.txt"
            argv = [self.exe, "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--color", "never",
                    "--output-last-message", Trusted(str(last))]
            if self.model:
                argv += ["-m", self.model]
            argv += ["-"]
            await self._run(argv, stdin, cwd=cwd)
            text = last.read_text(encoding="utf-8") if last.exists() else ""
        inp, outp = estimate_tokens(stdin), estimate_tokens(text)
        pin, pout = price_for(self.model or "")
        return LLMResponse(text, self.name, self.model or "codex-default", self.billing, inp, outp,
                           notional_usd=(inp * pin + outp * pout) / 1e6, estimated_tokens=True)
