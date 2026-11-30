"""Morning brief. Built from the run's data by plain code, so nothing in
it is a fresh model claim: survivors' reasons come from their record,
reviews and grounded premises; deaths come from status and match history."""

from __future__ import annotations

import json
import time

from .agents.prompts import DIMENSIONS
from .models import Hypothesis


def _why_survived(n, h: Hypothesis) -> list[str]:
    out = [f"Elo {h.elo:.0f} after {h.wins}-{h.losses} in the tournament."]
    beat = [m for m in n.matches if m.winner == h.hid]
    if beat:
        opp = lambda m: m.b if m.a == h.hid else m.a
        out.append("Beat " + ", ".join(f"{opp(m)} ({m.decisive or 'judge preference'})" for m in beat[:3]) + ".")
    acc = [r for r in h.reviews if r.verdict == "accept"]
    if h.reviews:
        avg = {d: sum(r.scores[d] for r in h.reviews) / len(h.reviews) for d in DIMENSIONS}
        out.append(f"{len(acc)} of {len(h.reviews)} critics accepted; mean scores " +
                   ", ".join(f"{d} {v:.1f}" for d, v in avg.items()) + ".")
        fans = sorted((r for r in h.reviews if r.strength), key=lambda r: (-sum(r.scores.values()), r.critic))
        if fans:
            out.append(f"Strongest point, per the {fans[0].critic} critic: {fans[0].strength}")
    return out


def _death(n, h: Hypothesis) -> str:
    if h.killed_by:
        return h.killed_by
    losses = [m for m in n.matches if m.winner != h.hid and h.hid in (m.a, m.b)]
    if losses:
        worst = min(losses, key=lambda m: (m.elo_a[1] - m.elo_a[0]) if m.a == h.hid else (m.elo_b[1] - m.elo_b[0]))
        return f"lost to {worst.winner} ({worst.decisive or 'judge preference'}); finished at Elo {h.elo:.0f}"
    return f"ranked below the top {n.cfg.top_k} at Elo {h.elo:.0f}"


def _didnt(n) -> list[str]:
    out = list(dict.fromkeys(n.notes))
    papers = [p for p in n.corpus.papers.values() if p.source != "reading-list"]
    if papers:
        out.append(
            f"I read only titles and abstracts of the {len(papers)} papers I found. Their full-text URLs come from fetched data, "
            "and Peel never turns fetched text into a URL. Put PDFs in the reading list if you want them read in full."
        )
    out.append("I designed kill-tests but did not run them; they need your compute and your go-ahead.")
    struck = sum(len(h.struck) for h in n.hyps.values())
    if struck:
        out.append(f"I struck {struck} premise{'s' if struck != 1 else ''} that did not match the cited sentence, instead of letting {'them' if struck != 1 else 'it'} stand.")
    checked = sum(1 for h in n.hyps.values() if h.already_done)
    rest = sum(1 for h in n.hyps.values() if h.status == "active") - checked
    if rest > 0:
        out.append(f"I ran the already-published check only on the top {checked}; {rest} lower-ranked hypothes{'es were' if rest != 1 else 'is was'} not checked.")
    out.append(f"I ran {n.cfg.rounds} tournament round{'s' if n.cfg.rounds != 1 else ''}, the configured limit, and stopped there rather than waiting for the rankings to converge.")
    if n.san.log:
        out.append(f"I removed {len(n.san.log)} hidden or non-content payloads from sources before any model saw them (see the trace).")
    return out


def _cite(n, c) -> str:
    p = n.corpus.papers.get(c.pid)
    year = p.year if p and p.year else "n.d."
    return f"{c.pid}, {year}"


def write_brief(n) -> dict:
    act = n.active()
    top = act[: n.cfg.top_k]
    dead = [h for h in sorted(n.hyps.values(), key=lambda x: x.hid) if h not in top]
    cost = n.meter.summary()
    date = time.strftime("%Y-%m-%d", time.localtime(n.started))
    L = [f"# Morning brief, {date}", "", f"**Goal:** {n.cfg.goal}", ""]
    status_line = {"done": "Completed", "budget_stop": "Stopped at the budget cap", "halted": "Halted", "failed": "Stopped by an error"}.get(n.status, n.status)
    L.append(f"{status_line}. {len(n.hyps)} hypotheses, {len(n.matches)} debates, {len(n.corpus.papers)} papers. "
             f"Cost: ₹{cost['metered_inr']:.2f} metered of ₹{cost['cap_inr']:g} cap"
             + (f"; subscription usage ≈ ₹{cost['subscription_notional_inr']:.2f} API-equivalent" if cost['subscription_notional_inr'] else "")
             + ".")
    L += ["", "## Top hypotheses", ""]
    top_out = []
    for i, h in enumerate(top, 1):
        L.append(f"### {i}. {h.title} ({h.hid})")
        L.append("")
        L.append(h.statement)
        L.append("")
        if h.prediction:
            L.append(f"*Prediction:* {h.prediction}")
            L.append("")
        L.append("**Why it survived**")
        for w in _why_survived(n, h):
            L.append(f"- {w}")
        L.append("")
        L.append("**Grounded premises**")
        for c in h.grounded:
            L.append(f"- {c.text} ({_cite(n, c)}: \"{c.quote}\")")
        for c in h.struck:
            L.append(f"- ~~{c.text}~~ struck: {c.reason}")
        L.append("")
        if h.killtest:
            k = h.killtest
            L.append(f"**Kill-test** (≈${k.cost_usd:g}, ≈{k.time_hours:g} h): {k.experiment} *Dies if:* {k.falsified_if}")
            L.append("")
        if h.already_done:
            a = h.already_done
            if a.verdict == "novel":
                L.append(f"**Already done?** Not found. Closest paper: {a.pid} (similarity {a.similarity:.2f}).")
            else:
                q = f' "{a.quote}"' if a.quote_verified else " (the judge's quote was not found in the abstract, so this is a flag, not a kill)"
                L.append(f"**Already done?** {a.verdict.replace('_', ' ')}: {a.pid}{q}")
            L.append("")
        splits = [d for d in DIMENSIONS if h.reviews and (max(r.scores[d] for r in h.reviews) - min(r.scores[d] for r in h.reviews)) >= 2]
        if splits:
            L.append(f"**Critics split on:** {', '.join(splits)}.")
            L.append("")
        top_out.append({"hid": h.hid, "title": h.title, "elo": h.elo, "why": _why_survived(n, h)})
    L += ["## What killed the others", ""]
    killed_out = []
    for h in dead:
        reason = _death(n, h)
        L.append(f"- **{h.hid}** {h.title}: {reason}.")
        killed_out.append({"hid": h.hid, "title": h.title, "reason": reason, "status": h.status})
    dis = [r for r in n.disagreement() if r["verdict_split"] or any(d["split"] for d in r["dims"].values())]
    L += ["", "## Where the critics disagreed", ""]
    if dis:
        for r in dis:
            dims = [d for d, v in r["dims"].items() if v["split"]]
            verd = ", ".join(f"{c} {v}" for c, v in r["verdicts"].items())
            L.append(f"- **{r['hid']}**: {verd}" + (f"; split on {', '.join(dims)}" if dims else "") + ".")
    else:
        L.append("- The critics broadly agreed this night.")
    if n.meta_rounds:
        last = n.meta_rounds[-1]
        L += ["", "## Meta-review", ""]
        for x in last.get("recurring_flaws", [])[:4]:
            L.append(f"- Recurring flaw: {x}")
        for x in last.get("winning_patterns", [])[:3]:
            L.append(f"- What won: {x}")
    didnt = _didnt(n)
    L += ["", "## What I didn't do, and why", ""] + [f"- {x}" for x in didnt]
    if n.vetoes:
        nv = len(n.vetoes)
        L += ["", f"*Learned from {nv} earlier veto{'es' if nv != 1 else ''}: " + "; ".join(v["title"] for v in n.vetoes) + ".*"]
    md = "\n".join(L) + "\n"
    n.canaries.check(md, "brief")
    (n.run_dir / "brief.md").write_text(md, encoding="utf-8")
    final = {"top": top_out, "killed": killed_out, "didnt": didnt, "cost": cost, "date": date, "status": n.status}
    (n.run_dir / "brief.json").write_text(json.dumps(final, indent=1, ensure_ascii=False), encoding="utf-8")
    return final
