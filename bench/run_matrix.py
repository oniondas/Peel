"""Run every (topic, variant, seed) night that isn't done yet, N at a time,
each in its own process (the taint registry is per process).

    python -m bench.run_matrix --seeds 3 --jobs 8
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import sys
import time
from pathlib import Path

from .night import VARIANTS
from .topics import TOPICS


async def one(sem, topic, variant, seed, out: Path, log):
    async with sem:
        d = out / topic / variant / f"s{seed}"
        if (d / "state.json").exists():
            return
        tr = d / "trace.jsonl"
        if tr.exists() and time.time() - tr.stat().st_mtime < 240:
            return  # another runner is on it
        try:
            (d / "_claim").mkdir(parents=True)
        except FileExistsError:
            if not tr.exists() or time.time() - tr.stat().st_mtime < 240:
                return
        if tr.exists():
            tr.unlink()  # stale half-run: start over
        t0 = time.time()
        p = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "bench.night", "--topic", topic, "--variant", variant, "--seed", str(seed),
            "--out", str(out), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        so, se = await p.communicate()
        line = {"topic": topic, "variant": variant, "seed": seed, "rc": p.returncode, "s": round(time.time() - t0),
                "out": so.decode()[-400:], "err": se.decode()[-600:] if p.returncode else ""}
        log.write(json.dumps(line) + "\n")
        log.flush()
        print(topic, variant, seed, p.returncode, line["out"][:160], flush=True)


async def main_async(a):
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    sem = asyncio.Semaphore(a.jobs)
    topics = [t["slug"] for t in TOPICS if not a.topics or t["slug"] in a.topics]
    variants = a.variants or VARIANTS
    # seed-major order: a complete first seed across everything lands first
    jobs = [(t, v, s) for s, t, v in itertools.product(range(1, a.seeds + 1), topics, variants)]
    with open(out / "matrix.log.jsonl", "a") as log:
        await asyncio.gather(*(one(sem, t, v, s, out, log) for t, v, s in jobs))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--topics", nargs="*")
    ap.add_argument("--variants", nargs="*")
    ap.add_argument("--out", default="bench/out/runs")
    asyncio.run(main_async(ap.parse_args()))


if __name__ == "__main__":
    main()
