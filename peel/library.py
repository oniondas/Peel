"""File survivors into library/: one Markdown note per hypothesis plus a
shared BibTeX file of every paper a survivor cites. File names are built
only from ids Peel minted (date + run + hid), never from titles."""

from __future__ import annotations

import re
from pathlib import Path
import time

from .safety.taint import Trusted, safe_path


def bib_key(pid: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", pid.lower())


def bibtex(p) -> str:
    authors = " and ".join(p.authors[:12]) or "Unknown"
    lines = [f"@misc{{{bib_key(p.pid)},", f"  title = {{{p.title}}},", f"  author = {{{authors}}},"]
    if p.year:
        lines.append(f"  year = {{{p.year}}},")
    if p.pid.startswith("arXiv:"):
        lines += [f"  eprint = {{{p.pid[6:]}}},", "  archivePrefix = {arXiv},"]
    if p.url:
        lines.append(f"  url = {{{p.url}}},")
    lines.append("}")
    return "\n".join(lines)


def file_survivors(n) -> list[str]:
    root = n.s.library_dir
    root.mkdir(parents=True, exist_ok=True)
    date = Trusted(time.strftime("%Y-%m-%d", time.localtime(n.started)))
    run = Trusted(re.sub(r"[^a-z0-9-]", "", n.run_id.lower())[-24:])
    written = []
    bib_path = safe_path(root, Trusted("peel.bib"))
    existing = bib_path.read_text(encoding="utf-8") if bib_path.exists() else ""
    new_bib = []
    for rank, h in enumerate(n.active()[: n.cfg.top_k], 1):
        name = Trusted(f"{run}-{h.hid}.md")
        path = safe_path(root, name)
        cites = sorted({c.pid for c in h.grounded})
        fm = ["---", f"id: {h.hid}", f"run: {n.run_id}", f"rank: {rank}", f"elo: {h.elo:.1f}",
              f"record: {h.wins}-{h.losses}", f"origin: {h.origin}", f"cites: [{', '.join(bib_key(c) for c in cites)}]", "---", ""]
        body = [f"# {h.title}", "", h.statement, ""]
        if h.mechanism:
            body += ["## Mechanism", "", h.mechanism, ""]
        if h.prediction:
            body += ["## Prediction", "", h.prediction, ""]
        body += ["## Premises", ""] + [f"- {c.text} [@{bib_key(c.pid)}] \"{c.quote}\"" for c in h.grounded] + [""]
        if h.killtest:
            k = h.killtest
            body += ["## Kill-test", "", k.experiment, "", f"Dies if: {k.falsified_if}", "",
                     f"Estimated ${k.cost_usd:g}, {k.time_hours:g} h. {k.resources}", ""]
        text = "\n".join(fm + body)
        n.canaries.check(text, "library")
        path.write_text(text, encoding="utf-8")
        written.append(str(path))
        for pid in cites:
            key = bib_key(pid)
            if f"{{{key}," not in existing and all(f"{{{key}," not in b for b in new_bib):
                new_bib.append(bibtex(n.corpus.papers[pid]))
    if new_bib:
        with open(bib_path, "a", encoding="utf-8") as fh:
            fh.write(("\n\n" if existing else "") + "\n\n".join(new_bib) + "\n")
    n.trace.emit("library.filed", files=[Path(p).name for p in written], bib_added=len(new_bib))
    return written
