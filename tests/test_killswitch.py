import asyncio
import json

from peel.safety.killswitch import request_kill
from conftest import demo_cfg, make_night


def test_kill_file_halts_in_flight_calls_fast(workdir):
    n = make_night(workdir, mode="live", cfg=demo_cfg(workdir))
    for role in n.gw.routing:
        n.gw._provider("scripted", n.gw.routing[role]["model"]).delay = 5.0  # every call hangs

    async def go():
        task = asyncio.create_task(n.run())
        await asyncio.sleep(0.4)
        request_kill(workdir / ".kill", "test kill", by="test")
        return await task

    state = asyncio.run(go())
    assert state["status"] == "halted"
    halt = state["safety"]["halt"]
    assert halt["by"] == "test"
    assert halt["stop_latency_ms"] < 500, halt
    saved = json.loads((workdir / "runs" / "r1" / "state.json").read_text())
    assert saved["status"] == "halted" and saved["safety"]["halt"]["stop_latency_ms"] == halt["stop_latency_ms"]
    assert any(e["kind"] == "kill.halt" for e in n.trace.events)


def test_expired_lease_halts(workdir):
    from peel.safety import lease

    n = make_night(workdir, mode="live", cfg=demo_cfg(workdir))
    n.enforce_lease = True
    lease.renew(n.s.lease_file, hours=-1)
    state = asyncio.run(n.run())
    assert state["status"] == "halted"
    assert any("lease" in x for x in state["notes"])
