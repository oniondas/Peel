"""Subscription CLIs driven headless: Claude Code (`claude -p`), Codex
(`codex exec`, ChatGPT plans) and Gemini CLI (`gemini`, Google AI plans).
Text only:

- claude: `--tools ""` disables every built-in tool, `--strict-mcp-config`
  loads no MCP servers, `--no-session-persistence` keeps nothing on disk.
- codex: `--sandbox read-only` in an empty temp directory, and the prompt
  tells it not to run commands. Codex has no switch that removes its shell
  tool entirely; see SAFETY.md for this limit.
- gemini: runs in an empty temp directory whose workspace settings allow no
  built-in tools and no MCP servers (the request carries zero function
  declarations), `--approval-mode plan` (read-only) as a second lock, and
  Peel's system prompt replaces the CLI's agent prompt via GEMINI_SYSTEM_MD.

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
import os
import shutil
import tempfile
from pathlib import Path

from ..cost import estimate_tokens, price_for
from ..safety.taint import Trusted, safe_argv
from .base import LLMRequest, LLMResponse, ProviderError, ProviderFatal

JSON_HINT = "\n\nReturn only one JSON object. No prose before or after it, no code fences."


_SIGNED_OUT = ("401", "unauthorized", "not logged in", "please log in", "please login", "login required",
               "not authenticated", "authentication required", "auth method", "no credentials", "api key not valid")


class _CLIProvider:
    billing = "subscription"
    timeout_s = 300
    login = ""  # the one-time sign-in command, shown when the CLI is signed out

    def _error(self, msg: str) -> ProviderError:
        low = msg.lower()
        if any(s in low for s in _SIGNED_OUT):
            return ProviderFatal(f"{self.name} can't sign in; run `{self.login}` once on this machine ({msg[-160:]})")
        retry = any(s in low for s in ("rate", "overloaded", "429", "timeout", "529", "resource_exhausted", "quota"))
        return ProviderError(f"{self.name}: {msg[-300:]}", retryable=retry)

    def __init__(self, model: str, procs: set | None = None):
        self.model = Trusted(model or "")
        self.procs = procs if procs is not None else set()

    async def _run(self, argv: list[str], stdin: str, cwd: str | None = None,
                   env: dict[str, str] | None = None, check: bool = True) -> tuple[str, str]:
        argv = safe_argv(argv)
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
            env={**os.environ, **env} if env else None,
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
        if proc.returncode != 0 and check:
            msg = err.decode("utf-8", "replace")[-300:] or out.decode("utf-8", "replace")[-300:]
            raise self._error(f"exited {proc.returncode}: {msg}")
        return out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


class ClaudeCLIProvider(_CLIProvider):
    name = "claude-cli"
    login = "claude"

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
    login = "codex login"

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
            # --ignore-user-config skips config.toml (and any MCP servers in it); sign-in still works
            argv = [self.exe, "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--color", "never",
                    "--ephemeral", "--ignore-user-config", "--output-last-message", Trusted(str(last))]
            if self.model:
                argv += ["-m", self.model]
            argv += ["-"]
            _, err = await self._run(argv, stdin, cwd=cwd)
            text = last.read_text(encoding="utf-8") if last.exists() else ""
        if not text.strip():
            raise self._error(f"no answer: {err[-300:]}")
        inp, outp = estimate_tokens(stdin), estimate_tokens(text)
        pin, pout = price_for(self.model or "")
        return LLMResponse(text, self.name, self.model or "codex-default", self.billing, inp, outp,
                           notional_usd=(inp * pin + outp * pout) / 1e6, estimated_tokens=True)


# Workspace settings for the throwaway directory gemini runs in. `tools.core` is an
# allowlist of built-in tools, so naming one that does not exist leaves none.
GEMINI_WORKSPACE = {"tools": {"core": ["peel_no_tools"]}, "mcp": {"allowed": ["peel_no_servers"]}}


class GeminiCLIProvider(_CLIProvider):
    name = "gemini-cli"
    login = "gemini"

    def __init__(self, model: str, procs=None):
        super().__init__(model, procs)
        exe = shutil.which("gemini")
        if not exe:
            raise ProviderError("`gemini` CLI not found on PATH (npm install -g @google/gemini-cli)")
        self.exe = Trusted(exe)

    async def complete(self, req: LLMRequest) -> LLMResponse:
        system = req.system + (JSON_HINT if req.json else "")
        with tempfile.TemporaryDirectory(prefix="peel-gemini-") as cwd:
            conf = Path(cwd) / ".gemini"
            conf.mkdir()
            (conf / "settings.json").write_text(json.dumps(GEMINI_WORKSPACE), encoding="utf-8")
            (conf / "system.md").write_text(system, encoding="utf-8")
            env = {"GEMINI_SYSTEM_MD": str(conf / "system.md"), "GEMINI_CLI_TRUST_WORKSPACE": "true", "NO_COLOR": "1"}
            argv = [self.exe, "--output-format", "json", "--approval-mode", "plan"]
            if self.model:
                argv += ["--model", self.model]
            # on API errors gemini exits non-zero and prints its JSON verdict on stderr
            out, err = await self._run(argv, req.prompt, cwd=cwd, env=env, check=False)
        data = _last_json_object(out) or _last_json_object(err)
        if data is None:
            if err.strip():
                raise self._error(err[-300:])
            raise ProviderError(f"gemini-cli returned non-JSON: {out[-200:]}", retryable=True)
        if data.get("error"):
            e = data["error"]
            raise self._error(f"{e.get('code', '')} {e.get('message', e)}" if isinstance(e, dict) else str(e))
        text = str(data.get("response") or "")
        models = (data.get("stats") or {}).get("models") or {}
        served = next(iter(models), self.model or "gemini-default")
        toks = [m.get("tokens") or {} for m in models.values()]
        inp = sum(int(t.get("prompt", 0) or t.get("input", 0) or 0) for t in toks)
        outp = sum(int(t.get("candidates", 0) or 0) + int(t.get("thoughts", 0) or 0) for t in toks)
        estimated = not toks
        if estimated:
            inp, outp = estimate_tokens(system + req.prompt), estimate_tokens(text)
        pin, pout = price_for(served)
        return LLMResponse(text, self.name, served, self.billing, inp, outp,
                           notional_usd=(inp * pin + outp * pout) / 1e6, estimated_tokens=estimated)


def _last_json_object(out: str) -> dict | None:
    """gemini prints startup warnings before its JSON on some terminals; take the final object."""
    try:
        d = json.loads(out)
        return d if isinstance(d, dict) else None
    except json.JSONDecodeError:
        pass
    i = out.rfind("\n{")
    while i != -1:
        try:
            d = json.loads(out[i + 1:])
            return d if isinstance(d, dict) else None
        except json.JSONDecodeError:
            i = out.rfind("\n{", 0, i)
    return None
