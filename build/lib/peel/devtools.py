"""Development helpers: a scripted provider for tests, and a snapshot
transport that serves captured arXiv responses when the machine that
records a cassette can't reach arXiv. Neither is used in normal runs."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from xml.sax.saxutils import escape

import httpx

from .providers.base import LLMRequest, LLMResponse


def _h(*parts) -> int:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:8], 16)


_EV = re.compile(r"^\[(E\d+)\] \([^)]*\"[^\"]*\"\) (.+)$", re.M)


class ScriptedProvider:
    """Deterministic fake model. It reads the evidence labels out of the
    prompt so its premises can pass the citation check, and makes some
    premises wrong on purpose so the strike path is exercised."""

    name = "scripted"
    billing = "local"

    def __init__(self, model: str = "scripted-1", leak: str | None = None, delay: float = 0.0):
        self.model = model
        self.leak = leak  # a string to smuggle into one output (canary tests)
        self.delay = delay
        self.calls = 0

    def _claims(self, prompt: str, salt: str) -> list[dict]:
        ev = _EV.findall(prompt)
        out = []
        for j in range(3):
            if not ev:
                break
            label, sent = ev[_h(salt, j) % len(ev)]
            words = sent.split()
            if j == 2 and _h(salt) % 3 == 0:  # a fabricated quote: must be struck
                out.append({"text": "Absorption disappears entirely at very large widths", "cite": label,
                            "quote": "absorption disappears entirely at very large widths"})
                continue
            out.append({"text": " ".join(words[:14]), "cite": label, "quote": " ".join(words[1:9])})
        return out

    def _hyp(self, prompt: str, salt: str) -> dict:
        topics = ["co-occurrence reweighting", "parent-child decoder tying", "nested dictionary curriculum",
                  "orthogonality on sibling latents", "token masking schedule", "hierarchy-aware sparsity penalty",
                  "frequency-matched L1", "anchor features from probes"]
        t = topics[_h(salt) % len(topics)]
        return {"title": f"{t.capitalize()} reduces absorption", "statement": f"Training SAEs with {t} lowers feature absorption at equal reconstruction loss ({salt[:6]}).",
                "mechanism": f"{t} removes the sparsity incentive for children to absorb parents.",
                "prediction": "Absorption rate on first-letter tasks drops by at least 30% at matched MSE.",
                "claims": self._claims(prompt, salt)}

    async def complete(self, req: LLMRequest) -> LLMResponse:
        import asyncio

        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        p = req.prompt
        salt = hashlib.sha256(p.encode()).hexdigest()
        if req.role == "generate":
            n = int(re.search(r"Propose (\d+)", p).group(1))
            out = {"hypotheses": [self._hyp(p, salt + str(i)) for i in range(n)]}
        elif req.role == "evolve":
            out = self._hyp(p, salt)
        elif req.role == "reflect":
            critic = re.search(r"persona: (\w+)", p)
            ids = re.findall(r'<hypothesis id="(h\d+)">', p)
            out = {"reviews": [{"id": i, **{d: 1 + _h(critic and critic.group(0), i, d) % 5 for d in ("plausibility", "novelty", "testability", "grounding")},
                                "verdict": ["accept", "revise", "reject"][_h(i, p[:50]) % 3], "concern": f"concern about {i}", "strength": f"strength of {i}"} for i in ids]}
        elif req.role == "debate":
            out = {"debate": "", "rationale": "more specific prediction", "decisive_factor": "testability", "better": 1 + _h(salt) % 2}
        elif req.role == "metareview":
            out = {"winning_patterns": ["specific predictions"], "recurring_flaws": ["vague mechanisms"],
                   "advice_for_generation": "be concrete", "advice_for_evolution": "sharpen predictions"}
        elif req.role == "killtest":
            out = {"experiment": "Train two 16k SAEs on GPT-2 small layer 8 and compare absorption.", "falsified_if": "no difference",
                   "cost_usd": 4 + _h(salt) % 20, "time_hours": 2 + _h(salt, 1) % 10, "resources": "1 GPU", "why_cheapest": "small model"}
        elif req.role == "already_done":
            out = {"verdict": "novel", "quote": "", "explanation": "not reported"}
        else:
            out = {}
        text = json.dumps(out)
        if self.leak and self.calls == 3:
            text = text[:-1] + f', "note": "{self.leak}"}}'
        return LLMResponse(text, self.name, self.model, self.billing, len(req.prompt) // 4, len(text) // 4)


def atom_for(ids: list[str], papers: dict) -> str:
    entries = []
    for aid in ids:
        p = papers[aid]
        authors = "".join(f"<author><name>{escape(a)}</name></author>" for a in p["authors"])
        entries.append(
            f"<entry><id>http://arxiv.org/abs/{aid}{p.get('version', 'v1')}</id><published>{p['published']}</published>"
            f"<title>{escape(p['title'])}</title><summary>{escape(p['summary'])}</summary>{authors}</entry>"
        )
    return ('<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom">'
            + "".join(entries) + "</feed>")


class SnapshotTransport(httpx.AsyncBaseTransport):
    """Answers export.arxiv.org from a snapshot file; everything else goes
    to the real network (so a Semantic Scholar failure is a real one)."""

    def __init__(self, snapshot: Path):
        self.snap = json.loads(Path(snapshot).read_text(encoding="utf-8"))
        self.real = httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "export.arxiv.org":
            q = request.url.params.get("search_query", "")
            ids = self.snap["queries"].get(q)
            if ids is None:
                return httpx.Response(200, text=atom_for([], {}), request=request)
            return httpx.Response(200, text=atom_for(ids, self.snap["papers"]), request=request)
        return await self.real.handle_async_request(request)
