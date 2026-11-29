import json
import shutil
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from peel.config import Settings  # noqa: E402
from peel.devtools import SnapshotTransport  # noqa: E402
from peel.pipeline import Night, RunConfig  # noqa: E402
from peel.safety.taint import REGISTRY, Trusted  # noqa: E402

EX = ROOT / "examples" / "sae"


class OfflineSnapshot(SnapshotTransport):
    """Snapshot for arXiv, and a hard failure for everything else, so tests never touch the network."""

    async def handle_async_request(self, request):
        if request.url.host == "export.arxiv.org":
            return await super().handle_async_request(request)
        raise httpx.ConnectError("offline test", request=request)


@pytest.fixture(autouse=True)
def _clean_registry():
    REGISTRY.clear()
    REGISTRY.on_block = None
    yield
    REGISTRY.clear()


@pytest.fixture
def workdir(tmp_path):
    shutil.copy(EX / "notes-absorption.pdf", tmp_path / "notes-absorption.pdf")
    return tmp_path


def demo_cfg(workdir, rounds=2):
    spec = json.loads((EX / "goal.json").read_text())
    return RunConfig(goal=Trusted(spec["goal"]), queries=[Trusted(q) for q in spec["queries"]],
                     reading_list=[workdir / "notes-absorption.pdf"], rounds=rounds, seed="testseed")


def make_night(workdir, mode="record", cassette=None, provider="scripted", cfg=None, run="r1", **env):
    s = Settings.load(workdir, {"ONION_PROVIDER": provider, **env})
    n = Night(s, cfg if mode != "replay" else None, mode, workdir / "runs" / run,
              cassette or (workdir / "c.jsonl"), enforce_lease=False)
    if mode != "replay":
        n.gw.client = httpx.AsyncClient(transport=OfflineSnapshot(EX / "arxiv_snapshot.json"))
    return n
