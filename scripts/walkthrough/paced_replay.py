"""Replay the demo cassette at a watchable pace (for screen recordings).

Same pipeline and same cassette as `onion replay`; it only waits PACE
seconds before each recorded model/API answer so the UI has time to show
the night unfolding. Usage: python paced_replay.py [--root DIR] [--pace 0.6]
"""

import argparse
import asyncio
import sys

from peel import llm
from peel.cli import main

ap = argparse.ArgumentParser()
ap.add_argument("--root", default=".")
ap.add_argument("--pace", type=float, default=0.6)
a = ap.parse_args()

_ask, _get = llm.Gateway.ask, llm.Gateway.http_get


async def ask(self, *args, **kw):
    await asyncio.sleep(a.pace)
    return await _ask(self, *args, **kw)


async def http_get(self, *args, **kw):
    await asyncio.sleep(a.pace)
    return await _get(self, *args, **kw)


llm.Gateway.ask, llm.Gateway.http_get = ask, http_get
sys.exit(main(["--root", a.root, "replay", "--check"]))
