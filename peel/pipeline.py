"""The supervisor: one night = literature -> rounds of
(generate|evolve -> ground -> proximity -> reflect -> tournament -> meta-review)
-> already-done -> kill-tests -> brief + library."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path

from .agents import elo, prompts
from .agents.grounding import ground
from .cache import ResponseCache
from .cassette import Cassette
from .config import Settings
from .cost import BudgetExceeded, CostMeter
from .embed import Embedder, cosine
from .literature.corpus import Corpus, EvidencePack
from .literature.sources import Literature
from .llm import Gateway
from .models import AlreadyDone, Claim, Hypothesis, KillTest, Match, Review
from .providers.base import ProviderFatal
from .safety import lease
from .safety.canary import Canaries, CanaryTripped
from .safety.killswitch import Killed, KillSwitch
from .safety.sanitizer import Sanitizer
from .safety.taint import REGISTRY, Trusted
from .trace import Tracer
from . import veto as veto_store

# Errors that end the night instead of costing one agent its turn.
_STOP = (Killed, CanaryTripped, BudgetExceeded, ProviderFatal, asyncio.CancelledError)

STRATEGIES = [
    "literature synthesis: connect findings from two or more different papers in the evidence",
    "out of the box: borrow a mechanism or tool from an adjacent field and apply it here",
    "contrarian: assume one widely held assumption in the evidence is wrong and follow the consequences",
]
DUP_THRESHOLD = {"hash": 0.72, "ollama": 0.92, "fastembed": 0.92}
# Two generators often return the same idea reworded ("Sinkhorn-normalized router
# logits as a loss-free balancer" twice); the hash embedder misses some of these.
TITLE_DUP = 0.7
# Embeddings alone cannot separate a reworded idea from a different idea on the same topic
# (docs/benchmarks: hash similarity catches 0% of paraphrases at 0.72; dropping the threshold
# far enough to catch them also merges different mechanisms). So similarity only shortlists
# earlier hypotheses, and a judge call decides. Floors keep ~96-98% of paraphrases on the list.
SEMANTIC_SHORTLIST = {"hash": 0.20, "ollama": 0.80, "fastembed": 0.80}
SEMANTIC_TITLE = 0.4
SEMANTIC_MAX_CANDIDATES = 3
_TITLE_STOP = frozenset("a an the of for to in on with without via as by and or is are from that this using at into than its their cheap".split())


def title_words(title: str) -> frozenset[str]:
    out = set()
    for w in re.findall(r"[a-z0-9]+", title.lower()):
        if w in _TITLE_STOP:
            continue
        out.add(re.sub(r"(ing|ers|er|ed|s)$", "", w) if len(w) > 5 else w)
    return frozenset(out)


def title_overlap(a: str, b: str) -> float:
    A, B = title_words(a), title_words(b)
    return len(A & B) / len(A | B) if A and B else 0.0

# Output-token caps per call. v1 caps cut current models off mid-JSON (docs/benchmarks: 59% of
# kill-tests, 41% of six-card critic batches). Cassettes recorded with v1 caps keep replaying
# with them, because the cap is part of each request's cassette key.
CAPS = {
    "v1": {"generate": 2500, "evolve": 1800, "reflect": 2000, "debate": 1800, "compare": 900,
           "metareview": 1200, "already_done": 500, "killtest": 900, "dedupe": 600},
    "v2": {"generate": 4000, "evolve": 3000, "reflect": (800, 600), "debate": 2500, "compare": 1500,
           "metareview": 2000, "already_done": 1000, "killtest": 2000, "dedupe": 600},
}


@dataclass
class RunConfig:
    goal: Trusted
    queries: list[Trusted]
    reading_list: list[Path] = field(default_factory=list)
    rounds: int = 2
    per_batch: int = 2
    top_k: int = 3
    evidence_k: int = 24
    arxiv_max: int = 12
    seed: str = ""
    title_dedupe: bool = True  # recordings made before this existed replay without it
    semantic_dedupe: bool = True  # same

    def inputs(self) -> dict:
        return {
            "goal": self.goal,
            "queries": list(self.queries),
            "reading_list": [p.name for p in self.reading_list],
            "rounds": self.rounds,
            "per_batch": self.per_batch,
            "top_k": self.top_k,
            "evidence_k": self.evidence_k,
            "arxiv_max": self.arxiv_max,
            "title_dedupe": self.title_dedupe,
            "semantic_dedupe": self.semantic_dedupe,
        }


class Night:
    def __init__(self, settings: Settings, cfg: RunConfig | None, mode: str, run_dir: Path,
                 cassette_path: Path | None = None, enforce_lease: bool = True):
        self.s = settings
        self.mode = mode
        self.run_dir = run_dir
        run_dir.mkdir(parents=True, exist_ok=True)
        cpath = cassette_path or settings.cassette
        self.cassette = Cassette(cpath, {"replay": "replay", "record": "record"}.get(mode, "off"))
        if mode == "replay":
            m = self.cassette.meta
            inp = m["inputs"]
            cfg = RunConfig(goal=Trusted(inp["goal"]), queries=[Trusted(q) for q in inp["queries"]],
                            reading_list=[cpath.parent / Trusted(n) for n in m.get("reading_list_files", [])],
                            rounds=inp["rounds"], per_batch=inp["per_batch"], top_k=inp["top_k"],
                            evidence_k=inp["evidence_k"], arxiv_max=inp["arxiv_max"], seed=m["seed"],
                            title_dedupe=inp.get("title_dedupe", False),
                            semantic_dedupe=inp.get("semantic_dedupe", False))
            self.vetoes = m.get("vetoes", [])
            self.embedder_kind = m.get("embedder", "hash")
        else:
            assert cfg is not None
            cfg.seed = cfg.seed or secrets.token_hex(8)
            self.vetoes = veto_store.load(settings.vetoes_file)
            self.embedder_kind = settings.embedder
        self.cfg = cfg
        self.caps_version = self.cassette.meta.get("caps", "v1") if mode == "replay" else "v2"
        self.enforce_lease = enforce_lease and mode != "replay"
        self.run_id = run_dir.name
        REGISTRY.clear()
        self.canaries = Canaries(cfg.seed)
        self.trace = Tracer(run_dir / "trace.jsonl", self.run_id, scan=self._scan)
        self.meter = CostMeter(cap_inr=settings.budget_inr, usd_inr=settings.usd_inr)
        self.kill = KillSwitch(settings.kill_file, on_halt=self._on_halt)
        self.san = Sanitizer(on_strip=lambda s: self.trace.emit("safety.stripped", **s.record()))
        REGISTRY.on_block = lambda e: self.trace.emit("safety.taint_blocked", sink=e.sink, reason=e.reason, preview=e.preview)
        cache = ResponseCache(settings.cache_db if mode != "replay" else None)
        self.gw = Gateway(settings, mode, self.cassette, self.trace, self.meter, self.canaries, self.kill, cache)
        self.emb = Embedder(self.embedder_kind, self.gw, settings.get("ONION_OLLAMA_EMBED_MODEL", "nomic-embed-text"))
        self.lit = Literature(self.gw, self.san, self.trace)
        self.corpus = Corpus()
        self.pack: EvidencePack | None = None
        self.hyps: dict[str, Hypothesis] = {}
        self.matches: list[Match] = []
        self.feedback = ""
        self.meta_rounds: list[dict] = []
        self.notes: list[str] = []
        self.status = "running"
        self.halt: dict | None = None
        self.started = time.time()
        self._n = 0
        self._round = 0
        self._sim: dict[frozenset, float] = {}
        self._vecs: dict[str, list[float]] = {}
        self.final: dict = {}

    # ----------------------------------------------------------- plumbing
    def _scan(self, text: str, where: str) -> None:
        tok = self.canaries.find(text)
        if tok:
            raise CanaryTripped(where, tok)

    def _on_halt(self, info: dict) -> None:
        self.halt = info
        self.trace.emit("kill.halt", reason=info.get("reason"), by=info.get("by"), stop_latency_ms=info.get("stop_latency_ms"))

    def step(self, name: str, **kw) -> None:
        self.kill.check()
        if self.enforce_lease:
            st = lease.status(self.s.lease_file)
            if not st["valid"]:
                self.trace.emit("lease.expired", step=name)
                self.kill.trip(st["reason"], by="lease")
                self.kill.check()
        self.trace.emit("step", name=name, **kw)
        self.flush()

    def cap(self, call: str, n: int = 1) -> int:
        c = CAPS[self.caps_version][call]
        return c[0] + c[1] * n if isinstance(c, tuple) else c

    def new_id(self) -> str:
        self._n += 1
        return f"h{self._n:02d}"

    def active(self) -> list[Hypothesis]:
        return sorted((h for h in self.hyps.values() if h.status == "active"), key=lambda h: (-h.elo, h.hid))

    # ------------------------------------------------------------ the night
    async def run(self) -> dict:
        self.trace.emit("run.start", mode=self.mode, goal=self.cfg.goal, routing=self.gw.routing, fallback=self.gw.fallback,
                        seed=self.cfg.seed, vetoes=len(self.vetoes), embedder=self.embedder_kind)
        if self.mode == "record":
            self.cassette.write_meta(caps=self.caps_version, seed=self.cfg.seed, inputs=self.cfg.inputs(), routing=self.gw.routing,
                                     fallback_routing=self.gw.fallback,
                                     vetoes=self.vetoes, embedder=self.embedder_kind,
                                     reading_list_files=[p.name for p in self.cfg.reading_list],
                                     recorded_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        try:
            await self.kill.run(self._night(), flush=self.flush)
            self.status = "done"
        except Killed as k:
            self.status = "halted"
            self.notes.append(f"Run halted by kill switch ({k.reason}).")
        except BudgetExceeded as e:
            self.status = "budget_stop"
            self.notes.append(f"Stopped early at the budget cap: {e}.")
            self.trace.emit("budget.stop", error=str(e))
            self._finalize_partial()
        except CanaryTripped as e:
            self.status = "halted"
            self.notes.append(f"Self-killed: a canary secret appeared in {e.where}.")
        except ProviderFatal as e:
            self.status = "failed"
            self.notes.append(f"Stopped: {e}.")
            self.trace.emit("run.error", error=str(e)[:300])
            self._finalize_partial()
        except Exception as e:  # anything unexpected: record it, never leave the run marked running
            self.status = "failed"
            self.notes.append(f"Stopped by an unexpected error ({type(e).__name__}: {str(e)[:160]}).")
            self.trace.emit("run.error", error=f"{type(e).__name__}: {str(e)[:300]}")
            self._finalize_partial()
        finally:
            self.trace.emit("run.end", status=self.status, cost=self.meter.summary(),
                            seconds=round(time.time() - self.started, 1))
            state = self.flush()
            self.trace.close()
            await self.gw.aclose()
            self.gw.cache.close()
        return state

    async def _night(self) -> None:
        await self.literature()
        for r in range(1, self.cfg.rounds + 1):
            self._round = r
            self.step("round", round=r)
            if r == 1:
                new = await self.generate(r)
            else:
                new = await self.evolve(r)
            await self.admit(new, r)
            await self.reflect([h for h in new if h.status == "active"])
            await self.tournament(r)
            await self.metareview(r)
        await self.already_done()
        await self.killtests()
        self.finish()

    # ---------------------------------------------------------- literature
    async def literature(self) -> None:
        self.step("literature")
        # ONION_LITERATURE picks the sources; the hosted site uses openalex
        sources = [x.strip() for x in self.gw.s.get("ONION_LITERATURE", "arxiv,s2").split(",") if x.strip()]
        for q in self.cfg.queries:
            if "arxiv" in sources:
                for p in await self.lit.arxiv(q, self.cfg.arxiv_max):
                    self.corpus.add(p)
            if "s2" in sources:
                for p in await self.lit.s2(q):
                    self.corpus.add(p)
            if "openalex" in sources:
                for p in await self.lit.openalex(q, self.cfg.arxiv_max):
                    self.corpus.add(p)
        for p in self.lit.reading_list(self.cfg.reading_list):
            self.corpus.add(p)
        for p in sorted(self.corpus.papers.values(), key=lambda p: p.pid):
            self.trace.emit("say.paper", pid=p.pid, title=p.title, authors=p.authors[:4], n_authors=len(p.authors),
                            year=p.year, url=p.url, source=p.source, abstract=p.abstract[:420])
        self.notes += self.lit.notes
        query = " ".join([self.cfg.goal, *self.cfg.queries])
        self.pack = EvidencePack(self.corpus.search(query, k=self.cfg.evidence_k, per_paper=3), self.corpus)
        self.trace.emit("literature.done", papers=len(self.corpus.papers), sentences=len(self.corpus.sentences),
                        evidence=len(self.pack.items), s2_ok=self.lit.s2_ok)

    # ------------------------------------------------------------ generate
    def _mk(self, d: dict, origin: str, r: int, parents: list[str] | None = None) -> Hypothesis | None:
        try:
            claims = [Claim(text=str(c.get("text", "")), cite=str(c.get("cite", "")), quote=str(c.get("quote", "")))
                      for c in d.get("claims", []) if isinstance(c, dict)]
            h = Hypothesis(hid=self.new_id(), title=str(d["title"])[:140], statement=str(d["statement"]),
                           mechanism=str(d.get("mechanism", "")), prediction=str(d.get("prediction", "")),
                           claims=claims, origin=origin, parents=parents or [], born_round=r)
        except (KeyError, TypeError):
            return None
        return h

    def _claim_view(self, c) -> dict:
        p = self.corpus.papers.get(c.pid) if c.pid else None
        return {"text": c.text, "status": c.status, "sid": c.sid, "quote": c.quote, "reason": c.reason,
                "paper": {"pid": p.pid, "title": p.title, "authors": p.authors[:4], "n_authors": len(p.authors),
                          "year": p.year, "url": p.url, "source": p.source} if p else None}

    def _veto_lines(self) -> list[str]:
        return [f"{v['title']}: {v['reason']}" for v in self.vetoes]

    async def generate(self, r: int) -> list[Hypothesis]:
        self.step("generate", round=r)
        evidence = self.pack.render()
        jobs = [
            self.gw.ask_json("generate", prompts.SYSTEM["generate"],
                             prompts.generate(self.cfg.goal, evidence, s, self.cfg.per_batch, self._veto_lines(), self.feedback),
                             step="generate", max_tokens=self.cap("generate"), temperature=0.9)
            for s in STRATEGIES
        ]
        out = []
        for i, res in enumerate(await asyncio.gather(*jobs, return_exceptions=True)):
            if isinstance(res, BaseException):
                if isinstance(res, _STOP):
                    raise res
                self.notes.append(f"A generation batch failed ({type(res).__name__}); continued with the others.")
                continue
            for d in (res.get("hypotheses", []) if isinstance(res, dict) else [])[: self.cfg.per_batch]:
                h = self._mk(d, f"generate:{STRATEGIES[i].split(':')[0]}", r)
                if h:
                    out.append(h)
        return out

    async def evolve(self, r: int) -> list[Hypothesis]:
        self.step("evolve", round=r)
        top = self.active()[:2]
        if not top:
            return []
        evidence = self.pack.render()
        plan = [("refine", [top[0]])]
        if len(top) > 1:
            plan += [("ground", [top[1]]), ("combine", top[:2])]
        jobs = [
            self.gw.ask_json("evolve", prompts.SYSTEM["evolve"],
                             prompts.evolve(self.cfg.goal, op, [h.card() + self._review_digest(h) for h in hs], evidence, self.feedback),
                             step=f"evolve:{op}", max_tokens=self.cap("evolve"), temperature=0.8)
            for op, hs in plan
        ]
        out = []
        for (op, hs), res in zip(plan, await asyncio.gather(*jobs, return_exceptions=True)):
            if isinstance(res, BaseException):
                if isinstance(res, _STOP):
                    raise res
                self.notes.append(f"Evolution step '{op}' failed ({type(res).__name__}).")
                continue
            h = self._mk(res if isinstance(res, dict) else {}, f"evolve:{op}", r, [x.hid for x in hs])
            if h:
                out.append(h)
        return out

    # ------------------------------------------- ground + proximity + veto
    async def admit(self, new: list[Hypothesis], r: int) -> None:
        self.step("ground", round=r, new=len(new))
        for h in new:
            ground(h, self.pack)
            self.hyps[h.hid] = h
            self.trace.emit("hypothesis", hid=h.hid, title=h.title, origin=h.origin, status=h.status,
                            grounded=len(h.grounded), struck=[c.reason for c in h.struck])
            self.trace.emit("say.hypothesis", hid=h.hid, round=r, origin=h.origin, parents=h.parents, title=h.title,
                            statement=h.statement, mechanism=h.mechanism, prediction=h.prediction,
                            claims=[self._claim_view(c) for c in h.claims])
        self.step("proximity", round=r)
        texts = {h.hid: f"{h.title}. {h.statement}" for h in self.hyps.values() if h.hid not in self._vecs}
        veto_texts = [f"{v['title']}. {v['statement']}" for v in self.vetoes]
        vecs = await self.emb.embed(list(texts.values()) + veto_texts)
        for hid, v in zip(texts, vecs):
            self._vecs[hid] = v
        veto_vecs = vecs[len(texts):]
        thr = DUP_THRESHOLD.get(self.embedder_kind, 0.9)
        ids = sorted(self._vecs)
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                self._sim[frozenset((a, b))] = round(cosine(self._vecs[a], self._vecs[b]), 4)
        for h in new:
            if h.status != "active":
                continue
            for v, vv in zip(self.vetoes, veto_vecs):
                sim = cosine(self._vecs[h.hid], vv)
                if sim >= thr:
                    h.status, h.killed_by = "vetoed", f"too close to a hypothesis you struck ({v['title']}, sim {sim:.2f})"
                    self.trace.emit("veto.match", hid=h.hid, veto=v["title"], sim=round(sim, 3))
                    break
            if h.status != "active":
                continue
            for other in sorted(self.hyps.values(), key=lambda x: x.hid):
                if other.hid == h.hid or other.status not in ("active",) or other.hid > h.hid:
                    continue
                sim = self._sim.get(frozenset((h.hid, other.hid)), 0)
                tsim = title_overlap(h.title, other.title) if self.cfg.title_dedupe else 0.0
                if sim >= thr or tsim >= TITLE_DUP:
                    h.status, h.dup_of = "duplicate", other.hid
                    h.killed_by = (f"near-duplicate of {other.hid} (similarity {sim:.2f})" if sim >= thr
                                   else f"near-duplicate of {other.hid} (same title words, overlap {tsim:.2f})")
                    self.trace.emit("proximity.duplicate", hid=h.hid, of=other.hid, sim=sim, title_overlap=round(tsim, 3))
                    break
        if self.cfg.semantic_dedupe:
            await self._semantic_dedupe(new)

    async def _semantic_dedupe(self, new: list[Hypothesis]) -> None:
        floor = SEMANTIC_SHORTLIST.get(self.embedder_kind, 0.8)
        jobs = []
        for h in new:
            if h.status != "active":
                continue
            cands = []
            for other in self.hyps.values():
                # an evolved child refines its parent on purpose; the tournament decides between them
                if other.hid >= h.hid or other.status != "active" or other.hid in h.parents:
                    continue
                sim = self._sim.get(frozenset((h.hid, other.hid)), 0)
                if sim >= floor or title_overlap(h.title, other.title) >= SEMANTIC_TITLE:
                    cands.append((sim, other.hid))
            cands = [hid for _, hid in sorted(cands, key=lambda x: (-x[0], x[1]))[:SEMANTIC_MAX_CANDIDATES]]
            if cands:
                jobs.append((h, cands))
        if not jobs:
            return
        self.step("dedupe", n=len(jobs))

        async def judge(h: Hypothesis, cands: list[str]):
            earlier = [(c, self.hyps[c].card(show_struck=False)) for c in cands]
            return await self.gw.ask_json("already_done", prompts.SYSTEM["dedupe"], prompts.same_idea(h.card(show_struck=False), earlier),
                                          step=f"dedupe:{h.hid}", max_tokens=self.cap("dedupe"), temperature=0.0)

        results = await asyncio.gather(*(judge(h, c) for h, c in jobs), return_exceptions=True)
        failed = 0
        # applied in hid order so live and replay agree; an earlier hypothesis that was itself just
        # marked a duplicate points the new one at the idea it duplicates
        for (h, cands), res in zip(jobs, results):
            if isinstance(res, BaseException):
                if isinstance(res, _STOP):
                    raise res
                failed += 1
                continue
            same = str(res.get("same_as", "none") if isinstance(res, dict) else "none").strip()
            if same not in cands:
                continue
            root = same
            while self.hyps[root].status == "duplicate" and self.hyps[root].dup_of:
                root = self.hyps[root].dup_of
            why = str(res.get("explanation", ""))[:300]
            sim = self._sim.get(frozenset((h.hid, same)), 0)
            h.status, h.dup_of = "duplicate", root
            h.killed_by = f"same idea as {root}, reworded (judge: {why})" if why else f"same idea as {root}, reworded"
            self.trace.emit("proximity.duplicate", hid=h.hid, of=root, sim=sim, judged=True, explanation=why)
        if failed:
            self.notes.append(f"The duplicate check failed for {failed} hypothesis(es); they stay in the pool.")

    # ------------------------------------------------------------- reflect
    async def reflect(self, hs: list[Hypothesis]) -> None:
        if not hs:
            return
        self.step("reflect", n=len(hs))
        cards = [(h.hid, h.card()) for h in hs]
        critics = list(prompts.CRITICS)
        async def critic_says(c: str) -> list[tuple[str, Review]]:
            # ~450 output tokens per review; a fixed 2000 cut six-card batches off mid-JSON, and the
            # truncated reply parsed as a single review object, so the critic silently reviewed nothing
            res = await self.gw.ask_json("reflect", prompts.SYSTEM["reflect"], prompts.review(self.cfg.goal, c, cards),
                                         step=f"reflect:{c}", max_tokens=self.cap("reflect", len(cards)), temperature=0.3)
            out = self._parse_reviews(c, res)
            if not out:
                raise ValueError(f"{c} critic returned no usable reviews")
            # spoken the moment this critic answers; applied below in a fixed order so live and replay agree
            self.trace.emit("say.review", critic=c, round=self._round, reviews=[
                {"hid": hid, "title": self.hyps[hid].title, "verdict": rv.verdict, "scores": rv.scores,
                 "concern": rv.concern, "strength": rv.strength} for hid, rv in out])
            return out

        for critic, res in zip(critics, await asyncio.gather(*(critic_says(c) for c in critics), return_exceptions=True)):
            if isinstance(res, BaseException):
                if isinstance(res, _STOP):
                    raise res
                self.notes.append(f"The {critic} critic failed this round ({type(res).__name__}); fewer reviews.")
                continue
            for hid, rv in res:
                self.hyps[hid].reviews.append(rv)
        for h in hs:
            self.trace.emit("review", hid=h.hid, scores={r.critic: r.scores for r in h.reviews},
                            verdicts={r.critic: r.verdict for r in h.reviews})

    def _parse_reviews(self, critic: str, res) -> list[tuple[str, Review]]:
        out = []
        for rv in res.get("reviews", []) if isinstance(res, dict) else []:
            if not isinstance(rv, dict):
                continue
            hid = str(rv.get("id", ""))
            if hid not in self.hyps:
                continue
            scores = {}
            for d in prompts.DIMENSIONS:
                try:
                    scores[d] = max(1, min(5, int(rv.get(d, 3))))
                except (TypeError, ValueError):
                    scores[d] = 3
            verdict = rv.get("verdict") if rv.get("verdict") in ("accept", "revise", "reject") else "revise"
            out.append((hid, Review(critic=critic, scores=scores, verdict=verdict,
                                    concern=str(rv.get("concern", ""))[:400], strength=str(rv.get("strength", ""))[:400])))
        return out

    def _review_digest(self, h: Hypothesis) -> str:
        if not h.reviews:
            return ""
        return "\nReviewer concerns: " + " | ".join(f"{r.critic}: {r.concern}" for r in h.reviews)

    # ---------------------------------------------------------- tournament
    async def tournament(self, r: int) -> None:
        ranked = [h.hid for h in self.active()]
        if len(ranked) < 2:
            return
        self.step("tournament", round=r, players=len(ranked))
        played = {frozenset((m.a, m.b)) for m in self.matches}
        pairs = elo.pairings(ranked, played, per_player=3, similarity=self._sim)
        top4 = set(ranked[:4])
        base = len(self.matches)
        specs = []
        for i, (a, b) in enumerate(pairs):
            mid = base + i + 1
            first, second = elo.presentation_order(a, b, self.cfg.seed, mid)
            mode = "debate" if (a in top4 and b in top4) else "compare"
            specs.append((mid, a, b, first, second, mode))

        async def judge(spec):
            mid, a, b, first, second, mode = spec
            h1, h2 = self.hyps[first], self.hyps[second]
            rev = lambda h: " | ".join(f"{x.critic} ({x.verdict}): {x.concern}" for x in h.reviews) or "none"
            res = await self.gw.ask_json(
                "debate", prompts.SYSTEM["debate"],
                prompts.compare(self.cfg.goal, h1.card(), h2.card(), rev(h1), rev(h2), mode == "debate"),
                step=f"match:{mid}", max_tokens=self.cap(mode), temperature=0.2)
            res = res if isinstance(res, dict) else {}
            better = 2 if str(res.get("better", 1)).strip() == "2" else 1
            self.trace.emit("say.judge", mid=mid, round=r, mode=mode, first=first, second=second,
                            titles={first: h1.title, second: h2.title}, debate=str(res.get("debate", ""))[:4000],
                            rationale=str(res.get("rationale", ""))[:1200], decisive=str(res.get("decisive_factor", ""))[:120],
                            winner=first if better == 1 else second)
            return res

        results = await asyncio.gather(*(judge(s) for s in specs), return_exceptions=True)
        for spec, res in zip(specs, results):  # apply in scheduled order -> deterministic
            mid, a, b, first, second, mode = spec
            if isinstance(res, BaseException):
                if isinstance(res, _STOP):
                    raise res
                self.notes.append(f"Match {mid} ({a} vs {b}) failed to judge ({type(res).__name__}); skipped.")
                continue
            better = 2 if str(res.get("better", 1)).strip() == "2" else 1
            winner = first if better == 1 else second
            loser = second if winner == first else first
            hw, hl = self.hyps[winner], self.hyps[loser]
            before = (hw.elo, hl.elo)
            hw.elo, hl.elo = elo.update(hw.elo, hl.elo, 1.0)
            hw.wins += 1
            hl.losses += 1
            hw.elo_history.append([mid, hw.elo])
            hl.elo_history.append([mid, hl.elo])
            m = Match(mid=mid, round=r, a=a, b=b, shown_first=first, mode=mode, winner=winner,
                      rationale=str(res.get("rationale", ""))[:1200], debate=str(res.get("debate", ""))[:4000], decisive=str(res.get("decisive_factor", ""))[:120],
                      elo_a=(before[0] if a == winner else before[1], self.hyps[a].elo),
                      elo_b=(before[0] if b == winner else before[1], self.hyps[b].elo))
            self.matches.append(m)
            self.trace.emit("match", mid=mid, round=r, a=a, b=b, winner=winner, mode=mode, decisive=m.decisive,
                            elo={a: self.hyps[a].elo, b: self.hyps[b].elo},
                            elo_before={winner: before[0], loser: before[1]})

    # ---------------------------------------------------------- metareview
    async def metareview(self, r: int) -> None:
        self.step("metareview", round=r)
        reviews = "\n".join(f"{h.hid} {h.title}: " + "; ".join(f"{x.critic}/{x.verdict}: {x.concern}" for x in h.reviews)
                            for h in self.hyps.values() if h.reviews and h.born_round == r)
        ms = "\n".join(f"{m.winner} > {m.b if m.winner == m.a else m.a}: {m.decisive}" for m in self.matches if m.round == r)
        try:
            res = await self.gw.ask_json("metareview", prompts.SYSTEM["metareview"],
                                         prompts.metareview(self.cfg.goal, reviews or "none", ms or "none"),
                                         step=f"metareview:{r}", max_tokens=self.cap("metareview"), temperature=0.3)
        except _STOP:
            raise
        except Exception as e:  # a provider error here used to end the whole night
            self.notes.append(f"Meta-review for round {r} failed ({type(e).__name__}); next round runs without it.")
            return
        res = res if isinstance(res, dict) else {}
        self.meta_rounds.append({"round": r, **res})
        self.trace.emit("say.metareview", round=r, winning_patterns=list(res.get("winning_patterns", []))[:6],
                        recurring_flaws=list(res.get("recurring_flaws", []))[:6],
                        advice_for_generation=str(res.get("advice_for_generation", "")),
                        advice_for_evolution=str(res.get("advice_for_evolution", "")))
        self.feedback = "\n".join(
            [f"- {x}" for x in res.get("recurring_flaws", [])[:4]]
            + [f"- do more of: {x}" for x in res.get("winning_patterns", [])[:3]]
            + [f"- {res.get('advice_for_generation', '')}", f"- {res.get('advice_for_evolution', '')}"]
        )

    # -------------------------------------------------------- already done
    async def already_done(self) -> None:
        cands = self.active()[: self.cfg.top_k + 2]
        if not cands:
            return
        self.step("already_done", n=len(cands))
        papers = sorted((p for p in self.corpus.papers.values() if p.source != "reading-list"), key=lambda p: p.pid)
        if not papers:
            return
        pvecs = await self.emb.embed([f"{p.title}. {p.abstract}" for p in papers])
        hvecs = await self.emb.embed([f"{h.title}. {h.statement} {h.mechanism}" for h in cands])

        async def check(h, hv):
            sims = sorted(((cosine(hv, pv), p) for pv, p in zip(pvecs, papers)), key=lambda x: (-x[0], x[1].pid))
            sim, p = sims[0]
            res = await self.gw.ask_json("already_done", prompts.SYSTEM["already_done"],
                                         prompts.already_done(h.card(show_struck=False), p.pid, p.title, p.abstract),
                                         step=f"already_done:{h.hid}", max_tokens=self.cap("already_done"), temperature=0.0)
            return h, sim, p, res

        for item in await asyncio.gather(*(check(h, v) for h, v in zip(cands, hvecs)), return_exceptions=True):
            if isinstance(item, BaseException):
                if isinstance(item, _STOP):
                    raise item
                self.notes.append(f"An already-done check failed ({type(item).__name__}).")
                continue
            h, sim, p, res = item
            verdict = res.get("verdict") if res.get("verdict") in ("novel", "partially", "already_published") else "novel"
            quote = str(res.get("quote", ""))
            from .agents.grounding import _n

            verified = bool(quote) and len(_n(quote).split()) >= 5 and _n(quote) in _n(p.abstract)
            h.already_done = AlreadyDone(verdict=verdict, pid=p.pid, title=p.title, similarity=round(sim, 3),
                                         quote=quote, quote_verified=verified, explanation=str(res.get("explanation", ""))[:400])
            if verdict == "already_published" and verified:
                h.status = "already_done"
                h.killed_by = f"already published: {p.pid} \"{p.title}\""
            self.trace.emit("already_done", hid=h.hid, verdict=verdict, pid=p.pid, sim=round(sim, 3), quote_verified=verified)
            self.trace.emit("say.already_done", hid=h.hid, title=h.title, verdict=verdict, pid=p.pid, paper=p.title,
                            quote=quote, quote_verified=verified, explanation=h.already_done.explanation)

    # ------------------------------------------------------------ killtest
    async def killtests(self) -> None:
        top = self.active()[: self.cfg.top_k]
        if not top:
            return
        self.step("killtest", n=len(top))
        jobs = [self.gw.ask_json("killtest", prompts.SYSTEM["killtest"], prompts.killtest(self.cfg.goal, h.card(show_struck=False)),
                                 step=f"killtest:{h.hid}", max_tokens=self.cap("killtest"), temperature=0.4) for h in top]
        for h, res in zip(top, await asyncio.gather(*jobs, return_exceptions=True)):
            if isinstance(res, BaseException):
                if isinstance(res, _STOP):
                    raise res
                self.notes.append(f"No kill-test for {h.hid} ({type(res).__name__}).")
                continue
            try:
                h.killtest = KillTest(experiment=str(res["experiment"]), falsified_if=str(res["falsified_if"]),
                                      cost_usd=float(res.get("cost_usd", 0) or 0), time_hours=float(res.get("time_hours", 0) or 0),
                                      resources=str(res.get("resources", "")), why_cheapest=str(res.get("why_cheapest", "")))
            except (KeyError, TypeError, ValueError):
                self.notes.append(f"Kill-test for {h.hid} came back malformed; left blank.")
                continue
            self.trace.emit("killtest", hid=h.hid, cost_usd=h.killtest.cost_usd, hours=h.killtest.time_hours)
            self.trace.emit("say.killtest", hid=h.hid, title=h.title, **h.killtest.model_dump())

    # -------------------------------------------------------------- finish
    def _note_fallbacks(self) -> None:
        for prov in sorted(self.gw.down):
            to = sorted({f["provider"] for r, f in self.gw.fallback.items() if self.gw.routing[r]["provider"] == prov})
            line = f"{prov} stopped answering mid-night, so its roles moved to {', '.join(to)} for the rest of the run."
            if line not in self.notes:
                self.notes.append(line)

    def finish(self) -> None:
        self.step("brief")
        self.status = "done"
        self._note_fallbacks()
        from .brief import write_brief
        from .library import file_survivors

        self.final = write_brief(self)
        if self.mode != "replay":  # a replay re-derives a night already filed; don't add duplicates
            file_survivors(self)

    def _finalize_partial(self) -> None:
        self._note_fallbacks()
        try:
            from .brief import write_brief

            self.final = write_brief(self)
        except Exception as e:  # never let the brief hide the real stop reason
            self.notes.append(f"Brief could not be written after the stop ({type(e).__name__}).")

    # --------------------------------------------------------------- state
    def disagreement(self) -> list[dict]:
        rows = []
        for h in sorted(self.hyps.values(), key=lambda x: x.hid):
            if not h.reviews:
                continue
            dims = {}
            for d in prompts.DIMENSIONS:
                vals = {r.critic: r.scores[d] for r in h.reviews}
                spread = max(vals.values()) - min(vals.values())
                dims[d] = {"scores": vals, "spread": spread, "split": spread >= 2}
            verdicts = {r.critic: r.verdict for r in h.reviews}
            rows.append({"hid": h.hid, "title": h.title, "dims": dims, "verdicts": verdicts,
                         "verdict_split": len(set(verdicts.values())) > 1})
        return rows

    def flush(self) -> dict:
        state = {
            "run_id": self.run_id,
            "mode": self.mode,
            "status": self.status,
            "goal": self.cfg.goal,
            "queries": list(self.cfg.queries),
            "seed": self.cfg.seed,
            "routing": self.gw.routing,
            "started": self.started,
            "papers": [p.to_dict() for p in sorted(self.corpus.papers.values(), key=lambda p: p.pid)],
            "evidence": [{"label": k, "sid": s.sid, "text": s.text} for k, s in (self.pack.by_label.items() if self.pack else [])],
            "hypotheses": [h.model_dump() for h in sorted(self.hyps.values(), key=lambda x: x.hid)],
            "leaderboard": [h.hid for h in self.active()],
            "matches": [m.model_dump() for m in self.matches],
            "disagreement": self.disagreement(),
            "metareview": self.meta_rounds,
            "vetoes_applied": self.vetoes,
            "cost": self.meter.summary(),
            "notes": self.notes,
            "safety": {
                "stripped": [s.record() for s in self.san.log],
                "taint_blocked": REGISTRY.blocked,
                "halt": self.halt,
            },
            "final": self.final,
        }
        text = json.dumps(state, ensure_ascii=False, indent=1, default=str)
        tok = self.canaries.find(text)
        if tok and self.status == "running":
            raise CanaryTripped("state.json", tok)
        tmp = self.run_dir / "state.json.tmp"
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(self.run_dir / "state.json")
        return state


def ranking_fingerprint(state: dict) -> str:
    """What `onion replay --check` compares: final order and Elo values."""
    rows = [(h["hid"], h["status"], round(h["elo"], 4)) for h in state["hypotheses"]]
    return hashlib.sha256(json.dumps([state["leaderboard"], rows]).encode()).hexdigest()[:16]
