"""`onion mcp`: Peel as an MCP server over stdio, so an assistant such as
Claude Desktop, Claude Code, Cursor or Codex can run nights and read briefs.

No SDK: MCP over stdio is newline-delimited JSON-RPC 2.0, and Peel needs only
initialize, tools/list and tools/call. Nights use the provider configured in
the environment or .env (ONION_PROVIDER and its key), with the usual nightly
cap and kill switch. Anything a night prints goes to stderr, never stdout.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import sys
from pathlib import Path

from .config import Settings
from .safety.killswitch import request_kill
from .safety.taint import Trusted

PROTOCOL = "2025-06-18"
RUN_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")

TOOLS = [
    {"name": "peel_run", "description": "Run one Peel night on a research goal: search papers, generate hypotheses, critique, "
     "rank them in an Elo tournament, and return the morning brief. Takes a few minutes. Uses the provider set in "
     "ONION_PROVIDER; metered spend stops at the nightly cap.",
     "inputSchema": {"type": "object", "required": ["goal"], "properties": {
         "goal": {"type": "string", "description": "The research goal, one or two sentences."},
         "query": {"type": "string", "description": "Paper search query (arXiv syntax allowed). Defaults to the goal."},
         "rounds": {"type": "integer", "minimum": 1, "maximum": 4, "default": 2}}}},
    {"name": "peel_demo", "description": "Replay the bundled recorded night with no keys and return its brief.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "peel_runs", "description": "List past nights, newest first.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "peel_brief", "description": "Return a night's morning brief (markdown).",
     "inputSchema": {"type": "object", "properties": {"run": {"type": "string", "default": "latest"}}}},
    {"name": "peel_veto", "description": "Strike a hypothesis so later nights avoid it and anything close to it.",
     "inputSchema": {"type": "object", "required": ["hid", "reason"], "properties": {
         "run": {"type": "string", "default": "latest"}, "hid": {"type": "string"}, "reason": {"type": "string"}}}},
    {"name": "peel_kill", "description": "Stop a running night now (sets the kill switch).",
     "inputSchema": {"type": "object", "properties": {}}},
]


class ToolError(Exception):
    pass


def _run_dir(s: Settings, run: str) -> Path:
    from .cli import _runs

    if run in ("", "latest"):
        runs = _runs(s)
        if not runs:
            raise ToolError("no nights yet")
        return runs[-1]
    if not RUN_ID.match(run) or not (s.runs_dir / run / "state.json").exists():
        raise ToolError(f"no such night: {run}")
    return s.runs_dir / run


def _brief(d: Path) -> str:
    f = d / "brief.md"
    return f.read_text(encoding="utf-8") if f.exists() else f"Night {d.name} has no brief yet."


def call(s: Settings, name: str, args: dict) -> str:
    from . import cli

    if name == "peel_runs":
        rows = []
        for d in reversed(cli._runs(s)):
            st = json.loads((d / "state.json").read_text(encoding="utf-8"))
            rows.append(f"{d.name}  [{st['status']}]  {st['goal']}")
        return "\n".join(rows) or "no nights yet"
    if name == "peel_brief":
        return _brief(_run_dir(s, str(args.get("run", "latest"))))
    if name == "peel_kill":
        request_kill(s.kill_file, "MCP peel_kill", by="mcp")
        return "Kill switch set. A running night stops within about 50 ms. Run `onion clear-kill` before the next night."
    if name == "peel_veto":
        from . import veto

        e = veto.add(s.vetoes_file, _run_dir(s, str(args.get("run", "latest"))), str(args["hid"]), str(args["reason"])[:500], by="mcp")
        return f"Struck {e['hid']} \"{e['title']}\". Later nights will avoid it."
    if cli._killed(s):
        raise ToolError("the kill switch is set; run `onion clear-kill` first")
    if name == "peel_demo":
        from .resources import find

        cassette = s.cassette if s.cassette.exists() else find("cassettes/demo.jsonl")
        d = cli._run_dir(s, "replay")
        asyncio.run(cli._night(s, None, "replay", d, cassette, False))
        return _brief(d)
    if name == "peel_run":
        from .pipeline import RunConfig

        if s.provider == "replay":
            raise ToolError("set ONION_PROVIDER (and its key) in the MCP server's environment to run real nights; "
                            "peel_demo works without one")
        goal = str(args.get("goal", "")).strip()
        if len(goal) < 12:
            raise ToolError("give a research goal of a sentence or so")
        rounds = max(1, min(4, int(args.get("rounds", 2))))
        cfg = RunConfig(goal=Trusted(goal), queries=[Trusted(str(args.get("query") or goal))], rounds=rounds)
        d = cli._run_dir(s, "mcp")
        st = asyncio.run(cli._night(s, cfg, "live", d, None, False))
        return f"Night {d.name} ended: {st['status']}.\n\n" + _brief(d)
    raise ToolError(f"unknown tool {name}")


def handle(s: Settings, msg: dict) -> dict | None:
    mid, method = msg.get("id"), msg.get("method", "")
    if mid is None:  # notifications need no answer
        return None
    if method == "initialize":
        result = {"protocolVersion": msg.get("params", {}).get("protocolVersion", PROTOCOL),
                  "capabilities": {"tools": {}}, "serverInfo": {"name": "peel", "version": "0.1.0"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        p = msg.get("params", {})
        try:
            with contextlib.redirect_stdout(sys.stderr):
                text, err = call(s, p.get("name", ""), p.get("arguments") or {}), False
        except (ToolError, KeyError, ValueError) as e:
            text, err = f"{type(e).__name__ if not isinstance(e, ToolError) else 'error'}: {e}", True
        result = {"content": [{"type": "text", "text": text}], "isError": err}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def serve_stdio(s: Settings, inp=None, out=None) -> None:
    inp, out = inp or sys.stdin, out or sys.stdout
    for line in inp:
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            reply = handle(s, msg)
        if reply is not None:
            out.write(json.dumps(reply, ensure_ascii=False) + "\n")
            out.flush()
