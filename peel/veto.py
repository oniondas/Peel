"""Human veto store. A struck hypothesis (and the reason) is shown to the
Generation agent on every later night, and anything too similar to it is
auto-struck at the Proximity step."""

from __future__ import annotations

import json
import time
from pathlib import Path


def load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


def add(path: Path, run_dir: Path, hid: str, reason: str, by: str = "cli") -> dict:
    state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
    h = next((x for x in state["hypotheses"] if x["hid"] == hid), None)
    if not h:
        raise KeyError(f"{hid} not found in {run_dir.name}")
    entry = {"run": state["run_id"], "hid": hid, "title": h["title"], "statement": h["statement"],
             "reason": reason.strip() or "no reason given", "by": by, "at": time.time()}
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry
