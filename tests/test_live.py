"""The live floor is built from say.* trace events; these check that every
agent's words reach the trace, and that a paced replay still ranks identically."""

import asyncio
import json
import shutil

import pytest

from peel.pipeline import ranking_fingerprint
from conftest import ROOT, make_night

DEMO = ROOT / "cassettes" / "demo.jsonl"


def _demo(tmp_path, run, pace=0.0):
    for f in ("demo.jsonl", "notes-absorption.pdf"):
        if not (tmp_path / f).exists():
            shutil.copy(ROOT / "cassettes" / f, tmp_path / f)
    n = make_night(tmp_path, mode="replay", cassette=tmp_path / "demo.jsonl", run=run)
    n.gw.pace = pace
    st = asyncio.run(n.run())
    events = [json.loads(l) for l in (tmp_path / "runs" / run / "trace.jsonl").read_text().splitlines()]
    return n, st, events


@pytest.mark.skipif(not DEMO.exists(), reason="demo cassette not recorded")
def test_every_agent_speaks_into_the_trace(tmp_path):
    n, st, ev = _demo(tmp_path, "speak")
    kinds = [e["kind"] for e in ev]
    says = lambda k: [e for e in ev if e["kind"] == k]
    assert len(says("say.paper")) == len(st["papers"])
    assert {e["hid"] for e in says("say.hypothesis")} == {h["hid"] for h in st["hypotheses"]}
    # every critic speaks once per round, with its concern for each hypothesis it saw
    assert sorted(e["critic"] for e in says("say.review")) == sorted(["methodologist", "skeptic", "novelty"] * 2)
    assert all(r["concern"] for e in says("say.review") for r in e["reviews"])
    # one judge ruling per match, agreeing with the match that was applied
    judged = {e["mid"]: e["winner"] for e in says("say.judge")}
    assert judged == {m["mid"]: m["winner"] for m in st["matches"]}
    assert any(e["debate"] for e in says("say.judge") if e["mode"] == "debate")
    # grounded premises carry their paper, so the UI can show a preview card
    cited = [c for e in says("say.hypothesis") for c in e["claims"] if c["status"] == "grounded"]
    assert cited and all(c["paper"] and c["paper"]["title"] and c["quote"] for c in cited)
    # agent.start always precedes the matching llm.call
    open_calls: dict = {}
    for e in ev:
        if e["kind"] == "agent.start":
            open_calls[e["step"]] = open_calls.get(e["step"], 0) + 1
        elif e["kind"] == "llm.call":
            assert open_calls.get(e["step"], 0) > 0, e["step"]
            open_calls[e["step"]] -= 1
    assert kinds.count("agent.start") == kinds.count("llm.call")
    assert says("say.killtest") and says("say.metareview") and says("say.already_done")


@pytest.mark.skipif(not DEMO.exists(), reason="demo cassette not recorded")
def test_paced_replay_ranks_identically(tmp_path):
    n0, fast, _ = _demo(tmp_path, "fast")
    n1, slow, ev = _demo(tmp_path, "slow", pace=0.01)
    assert ranking_fingerprint(fast) == ranking_fingerprint(slow) == n0.cassette.meta["fingerprint"]
    assert [m["winner"] for m in fast["matches"]] == [m["winner"] for m in slow["matches"]]
