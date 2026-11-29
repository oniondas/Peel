import asyncio
import json

import pytest

from peel.cassette import Cassette, CassetteMiss
from peel.pipeline import ranking_fingerprint
from conftest import ROOT, demo_cfg, make_night


def _record(workdir):
    n = make_night(workdir, mode="record", cfg=demo_cfg(workdir))
    st = asyncio.run(n.run())
    n.cassette.write_meta(fingerprint=ranking_fingerprint(st))
    return st


def test_replay_reproduces_identical_rankings(workdir):
    rec = _record(workdir)
    assert rec["status"] == "done" and len(rec["leaderboard"]) >= 3
    r1 = asyncio.run(make_night(workdir, mode="replay", run="p1").run())
    r2 = asyncio.run(make_night(workdir, mode="replay", run="p2").run())
    assert ranking_fingerprint(r1) == ranking_fingerprint(r2) == ranking_fingerprint(rec)
    strip = lambda s: [{k: v for k, v in h.items()} for h in s["hypotheses"]]
    assert strip(r1) == strip(rec)
    assert [m["winner"] for m in r1["matches"]] == [m["winner"] for m in rec["matches"]]
    assert r1["cost"]["metered_inr"] == 0
    b1 = (workdir / "runs" / "p1" / "brief.md").read_text()
    b0 = (workdir / "runs" / "r1" / "brief.md").read_text()
    assert b1 == b0


def test_replay_needs_no_keys_and_fails_loudly_on_drift(workdir):
    _record(workdir)
    c = Cassette(workdir / "c.jsonl", "replay")
    assert "fingerprint" in c.meta and "routing" in c.meta
    with pytest.raises(CassetteMiss):
        c.lookup("llm", {"prompt": "something never recorded"})


def test_brief_has_required_sections(workdir):
    _record(workdir)
    b = (workdir / "runs" / "r1" / "brief.md").read_text()
    for section in ("## Top hypotheses", "Why it survived", "## What killed the others", "## What I didn't do, and why"):
        assert section in b
    assert "Semantic Scholar was unavailable" in b  # fallback is logged in the brief
    assert "~~" in b  # struck premises are shown struck


@pytest.mark.skipif(not (ROOT / "cassettes" / "demo.jsonl").exists(), reason="demo cassette not recorded")
def test_bundled_demo_cassette_replays_to_its_recorded_ranking(tmp_path):
    import shutil

    for f in ("demo.jsonl", "notes-absorption.pdf"):
        shutil.copy(ROOT / "cassettes" / f, tmp_path / f)
    n = make_night(tmp_path, mode="replay", cassette=tmp_path / "demo.jsonl", run="demo")
    st = asyncio.run(n.run())
    assert st["status"] == "done"
    assert ranking_fingerprint(st) == n.cassette.meta["fingerprint"]
