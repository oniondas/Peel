"""One benchmark night: a topic, a pipeline variant and a seed.

    python -m bench.night --topic kv-cache --variant full --seed 1 --out bench/out/runs

Variants (each removes one stage, everything else unchanged):
  full          the shipped pipeline
  no_reflect    no critic reviews (tournament and evolution run without them)
  no_tournament rank by mean critic score instead of Elo debates
  no_evolve     later rounds generate fresh hypotheses instead of evolving winners
  no_grounding  premises are accepted without the citation check
  no_dedupe     no proximity (near-duplicate) filter
  no_meta       no meta-review feedback between rounds
  single_call   baseline: one model call proposes 3 ranked hypotheses
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path

from peel import pipeline
from peel.agents import prompts
from peel.cache import ResponseCache
from peel.config import Settings
from peel.pipeline import Night, RunConfig
from peel.safety.taint import Trusted, taint

from . import providers
from .corpora import load
from .topics import BY_SLUG

VARIANTS = ["full", "no_reflect", "no_tournament", "no_evolve", "no_grounding", "no_dedupe", "no_meta", "single_call"]
# test-time compute scaling: the full pipeline with 1, 2, 4 or 6 rounds (`full` is 3)
SCALING = {"full_r1": 1, "full_r2": 2, "full_r4": 4, "full_r6": 6}
# the full pipeline re-run after the fixes this benchmark motivated (v2 token caps, robust meta-review)
AFTER_FIX = {"full_v2": 3}
ROUNDS = 3

SINGLE_CALL_PROMPT = """Research goal: {goal}

<evidence>
{evidence}
</evidence>

Propose the 3 best hypotheses you can for this goal, ranked best first. They should be specific, falsifiable, mechanistic and go beyond the evidence. Each needs 2 to 4 premises. A premise is a factual statement from the evidence that your hypothesis builds on; give the evidence label in "cite" and copy an exact phrase of at least 6 words from that sentence into "quote". The hypothesis itself is your new conjecture and needs no citation.

Return JSON:
{{"hypotheses": [{{"title": "short title", "statement": "one or two sentence hypothesis", "mechanism": "why it would be true", "prediction": "a measurable prediction", "claims": [{{"text": "premise", "cite": "E3", "quote": "exact words from E3"}}]}}]}}"""


class BenchNight(Night):
    def __init__(self, *a, variant: str, topic: str, **kw):
        super().__init__(*a, **kw)
        self.variant = variant if variant not in SCALING and variant not in AFTER_FIX else "full"
        self.label = variant
        self.topic = topic
        self.gw.cache = ResponseCache(None)  # every seed must make its own calls

    async def literature(self) -> None:
        self.step("literature")
        for p in load(self.topic):
            p.title, p.abstract = taint(p.title, p.pid), taint(p.abstract, p.pid)
            self.corpus.add(p)
        from peel.literature.corpus import EvidencePack

        query = " ".join([self.cfg.goal, *self.cfg.queries])
        self.pack = EvidencePack(self.corpus.search(query, k=self.cfg.evidence_k, per_paper=3), self.corpus)
        self.trace.emit("literature.done", papers=len(self.corpus.papers), sentences=len(self.corpus.sentences),
                        evidence=len(self.pack.items), s2_ok=None)

    async def _night(self) -> None:
        if self.variant == "single_call":
            return await self._single_call()
        await super()._night()

    async def _single_call(self) -> None:
        await self.literature()
        self._round = 1
        self.step("generate", round=1)
        res = await self.gw.ask_json("generate", prompts.SYSTEM["generate"],
                                     SINGLE_CALL_PROMPT.format(goal=self.cfg.goal, evidence=self.pack.render()),
                                     step="generate", max_tokens=3500, temperature=0.9)
        hs = [h for d in (res.get("hypotheses", []) if isinstance(res, dict) else [])[:3]
              if (h := self._mk(d, "single_call", 1))]
        from peel.agents.grounding import check_claim

        for i, h in enumerate(hs):
            h.claims = [check_claim(c, self.pack) for c in h.claims]  # measured, not used to filter
            h.elo = 1200.0 - i  # keep the model's own order
            self.hyps[h.hid] = h
        self.step("brief")
        self.status = "done"

    # ------------------------------------------------------------ ablations
    async def generate(self, r: int):
        if r > 1:  # no_evolve: fresh batch, one per strategy, so the pool grows like evolve's
            keep = self.cfg.per_batch
            self.cfg.per_batch = 1
            try:
                return await super().generate(r)
            finally:
                self.cfg.per_batch = keep
        return await super().generate(r)

    async def evolve(self, r: int):
        if self.variant == "no_evolve":
            return await self.generate(r)
        return await super().evolve(r)

    async def admit(self, new, r):
        if self.variant == "no_grounding":
            orig = pipeline.ground
            pipeline.ground = _accept_all
            try:
                return await super().admit(new, r)
            finally:
                pipeline.ground = orig
        if self.variant == "no_dedupe":
            return await self._admit_no_dedupe(new, r)
        return await super().admit(new, r)

    async def _admit_no_dedupe(self, new, r):
        thr = pipeline.DUP_THRESHOLD.get(self.embedder_kind, 0.9)
        pipeline.DUP_THRESHOLD[self.embedder_kind] = 2.0  # nothing is ever that similar
        try:
            await super().admit(new, r)
        finally:
            pipeline.DUP_THRESHOLD[self.embedder_kind] = thr

    async def reflect(self, hs):
        if self.variant == "no_reflect":
            return
        await super().reflect(hs)
        if self.variant == "no_tournament":
            for h in self.hyps.values():
                if h.reviews:
                    mean = sum(sum(rv.scores.values()) / len(rv.scores) for rv in h.reviews) / len(h.reviews)
                    h.elo = round(1200 + 100 * (mean - 3), 4)

    async def tournament(self, r):
        if self.variant == "no_tournament":
            return
        await super().tournament(r)

    async def metareview(self, r):
        if self.variant == "no_meta":
            return
        await super().metareview(r)

    def finish(self) -> None:  # no brief/library side effects in the benchmark
        self.step("brief")
        self.status = "done"


def _accept_all(h, pack):
    """no_grounding: every cited premise is shown to critics and judges as supported."""
    for c in h.claims:
        s = pack.resolve(c.cite) if c.cite else None
        if s:
            c.sid, c.pid = s.sid, s.pid
        c.status, c.reason = "grounded", ""
    return h


def run(topic: str, variant: str, seed: int, out: Path) -> dict:
    providers.install()
    t = BY_SLUG[topic]
    run_dir = out / topic / variant / f"s{seed}"
    work = run_dir / "_work"
    work.mkdir(parents=True, exist_ok=True)
    s = Settings.load(work, overrides={
        "ONION_PROVIDER": "anthropic", "ONION_ANTHROPIC_MODEL": providers.MODEL,
        "ONION_BUDGET_INR": "200", "ONION_EMBEDDER": "hash", "ANTHROPIC_API_KEY": "set-in-bench",
    })
    rounds = {**SCALING, **AFTER_FIX}.get(variant, ROUNDS)
    cfg = RunConfig(goal=Trusted(t["goal"]), queries=[Trusted(t["query"])], rounds=rounds, per_batch=2,
                    top_k=3, evidence_k=24, seed=f"{topic}-{variant}-{seed}")
    night = BenchNight(s, cfg, "live", run_dir, enforce_lease=False, variant=variant, topic=topic)
    t0 = time.time()
    state = asyncio.run(night.run())
    state["bench"] = {"topic": topic, "variant": variant, "seed": seed, "wall_s": round(time.time() - t0, 1),
                      "model": providers.MODEL, "effort": providers.EFFORT, "rounds": rounds, "caps": night.caps_version}
    (run_dir / "state.json").write_text(json.dumps(state, ensure_ascii=False, indent=1, default=str))
    return state


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--topic", required=True)
    ap.add_argument("--variant", required=True, choices=VARIANTS + list(SCALING) + list(AFTER_FIX))
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", default="bench/out/runs")
    a = ap.parse_args()
    st = run(a.topic, a.variant, a.seed, Path(a.out))
    print(json.dumps({"status": st["status"], "cost_usd": st["cost"]["metered_usd"], "calls": st["cost"]["calls"],
                      "wall_s": st["bench"]["wall_s"], "top": st["leaderboard"][:3], "notes": st["notes"]}))


if __name__ == "__main__":
    main()
