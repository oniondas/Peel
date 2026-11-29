"""`onion watch`: poll an arXiv query; when a paper we haven't seen
appears, run a night unattended. Every cycle needs a valid dead-man lease
and no .kill file. The query is user-authored; nothing fetched is ever
used to build the next request."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import httpx

from .config import Settings
from .literature.sources import parse_arxiv
from .safety import lease
from .safety.killswitch import read_kill
from .safety.taint import Trusted, safe_url


def _seen_path(s: Settings) -> Path:
    return s.state_dir / "seen.json"


def _load_seen(s: Settings) -> set[str]:
    p = _seen_path(s)
    return set(json.loads(p.read_text())) if p.exists() else set()


def _save_seen(s: Settings, seen: set[str]) -> None:
    p = _seen_path(s)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(sorted(seen)))


async def poll(query: Trusted, max_results: int = 25) -> list:
    url = safe_url("arxiv.search", params={"search_query": query, "start": "0", "max_results": str(max_results),
                                           "sortBy": "submittedDate", "sortOrder": "descending"})
    async with httpx.AsyncClient() as c:
        r = await c.get(url, timeout=30)
        r.raise_for_status()
        return parse_arxiv(r.text)


async def watch(s: Settings, goal: Trusted, query: Trusted, interval: int, rounds: int, once: bool) -> int:
    from .cli import _night, _print_summary, _run_dir
    from .pipeline import RunConfig

    seen = _load_seen(s)
    first = not seen
    while True:
        if read_kill(s.kill_file):
            print("watch: .kill present, stopping")
            return 0
        st = lease.status(s.lease_file)
        if not st["valid"]:
            print(f"watch: {st['reason']}; halting")
            return 3
        try:
            papers = await poll(query)
        except httpx.HTTPError as e:
            print(f"watch: arXiv poll failed ({e}); retrying next interval")
            papers = []
        new = [p for p in papers if p.pid not in seen]
        seen |= {p.pid for p in papers}
        _save_seen(s, seen)
        stamp = time.strftime("%H:%M")
        if new and not first:
            print(f"[{stamp}] {len(new)} new paper(s), starting a night")
            cfg = RunConfig(goal=goal, queries=[query], rounds=rounds)
            run_dir = _run_dir(s, "watch")
            state = await _night(s, cfg, "live", run_dir, s.root / "cassettes" / f"{run_dir.name}.jsonl", True)
            _print_summary(state, run_dir)
        else:
            print(f"[{stamp}] {'baseline of ' + str(len(papers)) + ' papers recorded' if first else 'no new papers'}")
        first = False
        if once:
            return 0
        for _ in range(interval):
            if read_kill(s.kill_file):
                break
            await asyncio.sleep(1)
