"""`onion mcp` speaks newline-delimited JSON-RPC over stdio."""

import io
import json
import shutil
from pathlib import Path

from peel.config import Settings
from peel.mcp import serve_stdio

REPO = Path(__file__).resolve().parent.parent


def talk(s, *msgs):
    out = io.StringIO()
    serve_stdio(s, io.StringIO("".join(json.dumps(m) + "\n" for m in msgs)), out)
    return [json.loads(l) for l in out.getvalue().splitlines()]


def test_handshake_and_tool_list(tmp_path):
    s = Settings.load(tmp_path)
    init, tools = talk(s, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                       {"jsonrpc": "2.0", "method": "notifications/initialized"},
                       {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert init["result"]["serverInfo"]["name"] == "peel"
    names = {t["name"] for t in tools["result"]["tools"]}
    assert {"peel_run", "peel_demo", "peel_brief", "peel_runs", "peel_veto", "peel_kill"} <= names


def test_demo_then_brief_and_errors_are_tool_errors(tmp_path, monkeypatch):
    monkeypatch.delenv("ONION_PROVIDER", raising=False)
    shutil.copytree(REPO / "cassettes", tmp_path / "cassettes")
    s = Settings.load(tmp_path)
    demo, runs, brief, run = talk(
        s,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "peel_demo", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "peel_runs", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "peel_brief", "arguments": {"run": "../etc"}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "peel_run", "arguments": {"goal": "Find something new about SAEs"}}},
    )
    assert not demo["result"]["isError"] and "Morning brief" in demo["result"]["content"][0]["text"]
    assert "[done]" in runs["result"]["content"][0]["text"]
    assert brief["result"]["isError"]
    assert run["result"]["isError"] and "ONION_PROVIDER" in run["result"]["content"][0]["text"]
