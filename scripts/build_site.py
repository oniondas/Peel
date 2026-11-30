"""Build the hosted site (peel.bigdas.com) into a folder of static files.

    python scripts/build_site.py dist

Vercel runs this (see vercel.json) and serves dist/.

The site is the normal UI plus web/bridge.js, which answers the UI's /api
calls in the browser: recorded nights come from data/, and visitors' own
nights run in a Web Worker on Pyodide with their own key (web/worker.js).
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
# Recorded nights shown on the site, first is the default.
NIGHTS = [
    ("demo", "sae-absorption", "Sparse autoencoders"),
    ("live-kv", "kv-cache", "Long-context memory"),
    ("live-citations", "citations", "Honest citations"),
    ("live-moe", "moe-routing", "Mixture-of-experts routing"),
    ("live-spec", "speculative-decoding", "Speculative decoding"),
]


def replay(cassette: Path, run_id: str, topic: str, dest: Path) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([sys.executable, "-m", "peel", "--root", tmp, "replay", "--cassette", str(cassette)],
                       check=True, cwd=REPO, stdout=subprocess.DEVNULL)
        (src,) = [p for p in (Path(tmp) / "runs").iterdir() if (p / "state.json").exists()]
        out = dest / run_id
        out.mkdir(parents=True)
        for name in ("trace.jsonl", "brief.md"):
            shutil.copy(src / name, out / name)
        state = json.loads((src / "state.json").read_text(encoding="utf-8"))
        assert state["status"] == "done", f"{cassette.name} replayed as {state['status']}: {state.get('notes')}"
        state["run_id"] = run_id
        (out / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    titles = {h["hid"]: h["title"] for h in state["hypotheses"]}
    return {"id": run_id, "status": state["status"], "goal": state["goal"], "mode": "recorded",
            "n": len(state["hypotheses"]), "inr": 0, "topic": topic, "papers": len(state["papers"]),
            "debates": len(state["matches"]),
            "top": [titles[h] for h in state["leaderboard"][:3] if h in titles]}


def index_html() -> str:
    t = (REPO / "ui" / "index.html").read_text(encoding="utf-8")
    t = t.replace('"/ui/', '"ui/')
    t = t.replace('<link rel="stylesheet" href="ui/style.css">',
                  '<link rel="stylesheet" href="ui/style.css">\n<link rel="stylesheet" href="web/hosted.css">\n'
                  '<meta name="description" content="Peel, an overnight research co-scientist. Watch recorded nights, or run one in your browser with your own key.">')
    t = t.replace('<script src="ui/avatars.js"></script>', '<script src="web/bridge.js"></script>\n<script src="web/landing.js"></script>\n<script src="ui/avatars.js"></script>')
    assert "web/bridge.js" in t and "web/hosted.css" in t, "ui/index.html changed shape; update build_site.py"
    # vercel.json's Content-Security-Policy allows inline scripts only by hash
    csp = json.dumps(json.loads((REPO / "vercel.json").read_text(encoding="utf-8"))["headers"])
    for s in re.findall(r"<script>(.*?)</script>", t, re.S):
        h = "sha256-" + base64.b64encode(hashlib.sha256(s.encode()).digest()).decode()
        assert h in csp, f"inline script changed: put '{h}' in vercel.json script-src"
    return t


def main(out: Path) -> None:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    shutil.copytree(REPO / "ui", out / "ui")
    (out / "index.html").write_text(index_html(), encoding="utf-8")
    (out / "web").mkdir()
    for f in ("bridge.js", "landing.js", "worker.js", "hosted.css"):
        shutil.copy(REPO / "web" / f, out / "web" / f)
    (out / "py").mkdir()
    shutil.copy(REPO / "web" / "httpx_browser.py", out / "py" / "httpx_browser.py")
    with zipfile.ZipFile(out / "py" / "peel.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted((REPO / "peel").rglob("*.py")):
            z.write(f, f.relative_to(REPO).as_posix())
    runs = []
    for stem, rid, topic in NIGHTS:
        cas = REPO / "cassettes" / f"{stem}.jsonl"
        if cas.exists():
            runs.append(replay(cas, f"recorded-{rid}", topic, out / "data" / "runs"))
    (out / "data" / "runs.json").write_text(json.dumps(runs, ensure_ascii=False), encoding="utf-8")
    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    print(f"site: {out} ({size / 1e6:.1f} MB, {len(runs)} recorded nights)")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "dist").resolve())
