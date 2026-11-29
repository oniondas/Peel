"""Citation check. Deterministic, no model.

A premise counts as grounded only if:
1. it cites an evidence id that exists ([E7] or arXiv:xxxx#n),
2. its quote appears verbatim (after whitespace/case normalisation) in
   that sentence and is at least 5 words long, and
3. the premise text shares real content with the cited sentence
   (at least 2 stemmed content words and 25% of the premise's own).

Anything else is struck, with the reason recorded.
"""

from __future__ import annotations

import re

from ..literature.corpus import EvidencePack, stems
from ..models import Claim, Hypothesis

MIN_QUOTE_WORDS = 5
MIN_SHARED = 2
MIN_SHARED_FRAC = 0.25


def _n(t: str) -> str:
    t = str(t).lower().replace("’", "'").replace("“", '"').replace("”", '"')
    t = re.sub(r"[\"'`]", "", t)
    return " ".join(re.findall(r"[a-z0-9%.+-]+", t))


def check_claim(c: Claim, pack: EvidencePack) -> Claim:
    c = c.model_copy()
    if not c.cite:
        c.status, c.reason = "struck", "no citation"
        return c
    s = pack.resolve(c.cite)
    if not s:
        c.status, c.reason = "struck", f"cited {c.cite!r} does not exist"
        return c
    c.sid, c.pid = s.sid, s.pid
    q = _n(c.quote)
    if len(q.split()) < MIN_QUOTE_WORDS:
        c.status, c.reason = "struck", "quote missing or too short to verify"
        return c
    if q not in _n(s.text):
        c.status, c.reason = "struck", "quote is not in the cited sentence"
        return c
    cs, ss = stems(c.text), stems(s.text)
    shared = cs & ss
    if len(shared) < MIN_SHARED or len(shared) < MIN_SHARED_FRAC * max(1, len(cs)):
        c.status, c.reason = "struck", "premise says something the cited sentence does not"
        return c
    c.status, c.reason = "grounded", ""
    return c


def ground(h: Hypothesis, pack: EvidencePack) -> Hypothesis:
    h.claims = [check_claim(c, pack) for c in h.claims]
    if not h.grounded and h.status == "active":
        h.status = "ungrounded"
        h.killed_by = "no premise survived the citation check"
    return h
