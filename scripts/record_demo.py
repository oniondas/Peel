"""Record the bundled demo cassette (cassettes/demo.jsonl) with a live
provider. Use when the recording machine can't reach arXiv: arXiv is
answered from examples/sae/arxiv_snapshot.json, everything else
(Semantic Scholar, the model) is real.

    ONION_PROVIDER=claude-cli python scripts/record_demo.py [run-name]
"""

import asyncio
import json
import shutil
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from peel.cli import _print_summary  # noqa: E402
from peel.config import Settings  # noqa: E402
from peel.devtools import SnapshotTransport  # noqa: E402
from peel.pipeline import Night, RunConfig, ranking_fingerprint  # noqa: E402
from peel.safety.taint import Trusted  # noqa: E402
from peel.veto import load as load_vetoes  # noqa: E402

ex = ROOT / "examples" / "sae"
spec = json.loads((ex / "goal.json").read_text())
s = Settings.load(ROOT)
RUN = sys.argv[1] if len(sys.argv) > 1 else "demo-record"
cassette = ROOT / "cassettes" / ("demo.jsonl" if RUN == "demo-record" else f"{RUN}.jsonl")
for name in spec["reading_list"]:
    shutil.copy(ex / name, cassette.parent / name)
cfg = RunConfig(goal=Trusted(spec["goal"]), queries=[Trusted(q) for q in spec["queries"]],
                reading_list=[ex / n for n in spec["reading_list"]], rounds=spec["rounds"])


async def main():
    run_dir = ROOT / "runs" / RUN
    shutil.rmtree(run_dir, ignore_errors=True)
    n = Night(s, cfg, "record", run_dir, cassette, enforce_lease=False)
    n.vetoes = load_vetoes(ex / "vetoes.jsonl")
    n.gw.client = httpx.AsyncClient(transport=SnapshotTransport(ex / "arxiv_snapshot.json"))
    state = await n.run()
    if state["status"] == "done":
        n.cassette.write_meta(fingerprint=ranking_fingerprint(state))
    _print_summary(state, run_dir)


asyncio.run(main())
