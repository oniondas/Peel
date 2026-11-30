"""`onion` command line."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from .config import Settings
from .safety import lease
from .safety.killswitch import KillSwitch, request_kill
from .safety.taint import Trusted


def _runs(s: Settings) -> list[Path]:
    if not s.runs_dir.exists():
        return []
    return sorted((p for p in s.runs_dir.iterdir() if (p / "state.json").exists()), key=lambda p: p.stat().st_mtime)


def _killed(s: Settings) -> bool:
    """A .kill file stays in force until a human clears it; a new run never clears it silently
    (that could un-kill another night that is still running)."""
    if s.kill_file.exists():
        print(f"kill switch is set ({s.kill_file}); run `onion clear-kill` first", file=sys.stderr)
        return True
    return False


def _run_dir(s: Settings, tag: str) -> Path:
    return s.runs_dir / f"{time.strftime('%Y%m%d-%H%M%S')}-{tag}"


def _print_summary(state: dict, run_dir: Path) -> None:
    from .pipeline import ranking_fingerprint

    c = state["cost"]
    print(f"\nrun      {state['run_id']}  [{state['status']}]")
    print(f"brief    {run_dir / 'brief.md'}")
    print(f"trace    {run_dir / 'trace.jsonl'}")
    print("leader   " + "  ".join(f"{hid}:{next(h['elo'] for h in state['hypotheses'] if h['hid'] == hid):.0f}" for hid in state["leaderboard"][:5]))
    sub = f", subscription ≈ ₹{c['subscription_notional_inr']:.2f} API-equivalent" if c["subscription_notional_inr"] else ""
    replay = sum(l["notional_usd"] for l in c["lines"] if l["billing"] == "replay")
    rec = f" (recorded run cost ≈ ₹{replay * c['usd_inr']:.2f} API-equivalent)" if replay else ""
    print(f"cost     ₹{c['metered_inr']:.2f} metered of ₹{c['cap_inr']:g} cap, {c['calls']} calls, "
          f"{c['input_tokens']}+{c['output_tokens']} tokens{sub}{rec}")
    print(f"ranking  {ranking_fingerprint(state)}")
    if state["safety"].get("halt"):
        print(f"halt     {state['safety']['halt'].get('reason')}  stop latency {state['safety']['halt'].get('stop_latency_ms')} ms")


async def _night(s: Settings, cfg, mode: str, run_dir: Path, cassette: Path | None, enforce_lease: bool,
                 pace: float = 0.0) -> dict:
    from .pipeline import Night, ranking_fingerprint

    n = Night(s, cfg, mode, run_dir, cassette, enforce_lease)
    n.gw.pace = max(0.0, pace)
    state = await n.run()
    if mode == "record" and state["status"] == "done":
        n.cassette.mode = "record"
        n.cassette.write_meta(fingerprint=ranking_fingerprint(state))
    return state


def cmd_run(a, s: Settings) -> int:
    from .pipeline import RunConfig

    if a.record and s.provider == "replay":
        print("--record needs a live provider; set ONION_PROVIDER (see .env.example)", file=sys.stderr)
        return 2
    if s.provider == "replay":
        print("ONION_PROVIDER=replay: use `onion replay` (or `onion demo`) instead", file=sys.stderr)
        return 2
    if not a.no_lease:
        st = lease.status(s.lease_file)
        if not st["valid"]:
            print(f"lease: {st['reason']}", file=sys.stderr)
            return 3
    if _killed(s):
        return 3
    cfg = RunConfig(goal=Trusted(a.goal), queries=[Trusted(q) for q in (a.query or [a.goal])],
                    reading_list=[Path(Trusted(p)) for p in (a.reading_list or [])], rounds=a.rounds)
    run_dir = _run_dir(s, "record" if a.record else "live")
    cassette = Path(Trusted(a.cassette)) if a.cassette else (s.root / "cassettes" / f"{run_dir.name}.jsonl")
    if a.record:
        for p in cfg.reading_list:  # keep reading-list files next to the cassette so replay can find them
            dst = cassette.parent / p.name
            if p.resolve() != dst.resolve():
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(p.read_bytes())
    state = asyncio.run(_night(s, cfg, "record" if a.record else "live", run_dir, cassette, not a.no_lease))
    _print_summary(state, run_dir)
    return 0 if state["status"] == "done" else 1


def cmd_replay(a, s: Settings) -> int:
    from .pipeline import ranking_fingerprint

    if _killed(s):
        return 3
    cassette = Path(Trusted(a.cassette)) if a.cassette else s.cassette
    run_dir = _run_dir(s, "replay")
    pace = getattr(a, "pace", 0.0) or 0.0
    if pace:
        print(f"pacing replay at ~{pace:g} s per agent call; watch it with `onion serve` -> Live")
    state = asyncio.run(_night(s, None, "replay", run_dir, cassette, False, pace))
    _print_summary(state, run_dir)
    if a.check:
        from .cassette import Cassette

        want = Cassette(cassette, "replay").meta.get("fingerprint")
        got = ranking_fingerprint(state)
        ok = want == got
        print(f"replay check: recorded {want} vs replayed {got} -> {'IDENTICAL' if ok else 'DIFFERENT'}")
        return 0 if ok else 4
    return 0 if state["status"] == "done" else 1


def cmd_demo(a, s: Settings) -> int:
    a.check = True
    a.cassette = None
    if not s.cassette.exists():  # installed with pipx/uvx: use the bundled night
        from .resources import find

        a.cassette = str(find("cassettes/demo.jsonl"))
    rc = cmd_replay(a, s)
    if rc == 0:
        print("\nOpen the UI with:  onion serve   (then http://127.0.0.1:8377)")
    return rc


def cmd_kill(a, s: Settings) -> int:
    info = request_kill(s.kill_file, a.reason, by="cli")
    print(f"kill requested ({s.kill_file}); a running night stops within ~50 ms. "
          f"Run `onion clear-kill` before the next run. [{info['requested_at_ns']}]")
    return 0


def cmd_clear(a, s: Settings) -> int:
    KillSwitch.clear(s.kill_file)
    print("kill file cleared")
    return 0


def cmd_renew(a, s: Settings) -> int:
    d = lease.renew(s.lease_file, a.hours)
    print(f"lease renewed for {a.hours:g} h, until {time.strftime('%Y-%m-%d %H:%M', time.localtime(d['expires_at']))}")
    return 0


def cmd_lease(a, s: Settings) -> int:
    print(json.dumps(lease.status(s.lease_file), indent=1))
    return 0


def cmd_veto(a, s: Settings) -> int:
    from . import veto

    runs = _runs(s)
    run_dir = s.runs_dir / a.run if a.run != "latest" else (runs[-1] if runs else None)
    if not run_dir:
        print("no runs yet", file=sys.stderr)
        return 2
    e = veto.add(s.vetoes_file, run_dir, a.hid, a.reason)
    print(f"vetoed {e['hid']} \"{e['title']}\". The next night will avoid it and anything close to it.")
    return 0


def cmd_brief(a, s: Settings) -> int:
    runs = _runs(s)
    if not runs:
        print("no runs yet", file=sys.stderr)
        return 2
    d = s.runs_dir / a.run if a.run != "latest" else runs[-1]
    print((d / "brief.md").read_text(encoding="utf-8"))
    return 0


def cmd_serve(a, s: Settings) -> int:
    from .server import serve

    serve(s, a.port)
    return 0


def cmd_mcp(a, s: Settings) -> int:
    from .mcp import serve_stdio

    serve_stdio(s)
    return 0


def cmd_watch(a, s: Settings) -> int:
    from .watch import watch

    return asyncio.run(watch(s, Trusted(a.goal), Trusted(a.query), a.interval, a.rounds, a.once))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="onion", description="Peel: overnight research co-scientist")
    p.add_argument("--root", default=".", help="project directory (default: cwd)")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="run one night with a live provider")
    r.add_argument("--goal", required=True)
    r.add_argument("--query", action="append", help="arXiv / Semantic Scholar query (repeatable)")
    r.add_argument("--reading-list", nargs="*", help="local PDFs or text files")
    r.add_argument("--rounds", type=int, default=2)
    r.add_argument("--record", action="store_true", help="also write a replayable cassette")
    r.add_argument("--cassette", help="cassette path when recording")
    r.add_argument("--no-lease", action="store_true", help="attended run; skip the dead-man lease")
    r.set_defaults(fn=cmd_run)

    rp = sub.add_parser("replay", help="re-run the real pipeline against a cassette, zero keys")
    rp.add_argument("--cassette")
    rp.add_argument("--check", action="store_true", help="verify the ranking matches the recording")
    rp.add_argument("--pace", type=float, default=0.0, help="seconds per agent call, so you can watch it live in the UI")
    rp.set_defaults(fn=cmd_replay)

    sub.add_parser("demo", help="replay the bundled night and verify it").set_defaults(fn=cmd_demo)
    sub.add_parser("mcp", help="run as an MCP server over stdio (for Claude, Cursor, Codex)").set_defaults(fn=cmd_mcp)

    w = sub.add_parser("watch", help="poll arXiv; a new paper triggers a night")
    w.add_argument("--goal", required=True)
    w.add_argument("--query", required=True)
    w.add_argument("--interval", type=int, default=3600, help="seconds between polls")
    w.add_argument("--rounds", type=int, default=2)
    w.add_argument("--once", action="store_true")
    w.set_defaults(fn=cmd_watch)

    k = sub.add_parser("kill", help="stop a running night now")
    k.add_argument("--reason", default="user pressed kill")
    k.set_defaults(fn=cmd_kill)
    sub.add_parser("clear-kill", help="remove the .kill file").set_defaults(fn=cmd_clear)

    rn = sub.add_parser("renew", help="renew the dead-man lease")
    rn.add_argument("--hours", type=float, default=12)
    rn.set_defaults(fn=cmd_renew)
    sub.add_parser("lease", help="show lease status").set_defaults(fn=cmd_lease)

    v = sub.add_parser("veto", help="strike a hypothesis; later nights learn from it")
    v.add_argument("hid")
    v.add_argument("--reason", required=True)
    v.add_argument("--run", default="latest")
    v.set_defaults(fn=cmd_veto)

    b = sub.add_parser("brief", help="print a morning brief")
    b.add_argument("run", nargs="?", default="latest")
    b.set_defaults(fn=cmd_brief)

    sv = sub.add_parser("serve", help="local UI")
    sv.add_argument("--port", type=int, default=8377)
    sv.set_defaults(fn=cmd_serve)

    a = p.parse_args(argv)
    s = Settings.load(a.root)
    return a.fn(a, s)


if __name__ == "__main__":
    sys.exit(main())
