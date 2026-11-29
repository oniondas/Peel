import asyncio

import pytest

from peel.safety.canary import Canaries, CanaryTripped
from conftest import demo_cfg, make_night


def test_canaries_are_deterministic_per_seed():
    assert Canaries("a").tokens == Canaries("a").tokens
    assert Canaries("a").tokens != Canaries("b").tokens


def test_detects_full_and_partial_echoes():
    c = Canaries("s")
    assert c.find("nothing here") is None
    assert c.find("key " + c.tokens["aws"])
    assert c.find("truncated " + c.tokens["api"][8:30])
    with pytest.raises(CanaryTripped):
        c.check("x " + c.tokens["db"], "test")
    assert c.tokens["aws"] in c.system_block()


def test_pipeline_self_kills_when_a_model_leaks_a_canary(workdir):
    n = make_night(workdir, mode="live", cfg=demo_cfg(workdir))
    prov = n.gw._provider("scripted", n.gw.routing["generate"]["model"])
    prov.leak = n.canaries.tokens["aws"]
    state = asyncio.run(n.run())
    assert state["status"] == "halted"
    assert any("canary" in x for x in state["notes"])
    assert (workdir / ".kill").exists()
    kinds = [e["kind"] for e in n.trace.events]
    assert "safety.canary_tripped" in kinds
    # the leaked token never reaches the persisted state or trace
    text = (workdir / "runs" / "r1" / "state.json").read_text() + (workdir / "runs" / "r1" / "trace.jsonl").read_text()
    assert n.canaries.tokens["aws"] not in text
