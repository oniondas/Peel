"""Sentence-level evidence store. Every citable sentence gets a stable id
(``<paper id>#<n>``), and every claim must cite one of these ids."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from .sources import Paper

STOP = set(
    "a an and are as at be been but by can could do does for from had has have how if in into is it its may "
    "might more most no not of on or our such than that the their them then there these they this those to "
    "was we were what when where which while who why will with would also both each other only same so some "
    "very via using use used show shows shown here paper work approach method methods propose proposed results "
    "find found study studies new however based across between over under one two three".split()
)
_WORD = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\[])")


def content_words(text: str) -> list[str]:
    return [w for w in _WORD.findall(str(text).lower()) if w not in STOP and len(w) > 2]


def stem(w: str) -> str:
    for suf in ("ization", "ations", "ation", "ments", "ment", "ness", "ities", "ity", "ing", "ies", "ers", "er", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[: -len(suf)]
    return w


def stems(text: str) -> set[str]:
    return {stem(w) for w in content_words(text)}


def split_sentences(text: str) -> list[str]:
    out = []
    for chunk in str(text).split("\n"):
        for s in _SENT.split(chunk.strip()):
            s = s.strip()
            if len(s) >= 25:
                out.append(s)
    return out


@dataclass
class Sentence:
    sid: str
    pid: str
    text: str


class Corpus:
    def __init__(self) -> None:
        self.papers: dict[str, Paper] = {}
        self.sentences: dict[str, Sentence] = {}
        self._tf: dict[str, Counter] = {}
        self._df: Counter = Counter()

    def add(self, p: Paper) -> bool:
        if p.pid in self.papers:
            return False
        self.papers[p.pid] = p
        for i, s in enumerate(split_sentences(p.text()), start=1):
            sid = f"{p.pid}#{i}"
            self.sentences[sid] = Sentence(sid, p.pid, s)
            tf = Counter(stem(w) for w in content_words(s))
            self._tf[sid] = tf
            self._df.update(tf.keys())
        return True

    def search(self, query: str, k: int = 20, per_paper: int = 3) -> list[Sentence]:
        """BM25 over sentences, capped per paper so one paper can't flood the pack."""
        q = [stem(w) for w in content_words(query)]
        n = max(1, len(self._tf))
        avg = sum(sum(t.values()) for t in self._tf.values()) / n
        scored = []
        for sid, tf in self._tf.items():
            dl = sum(tf.values()) or 1
            score = 0.0
            for w in q:
                f = tf.get(w, 0)
                if not f:
                    continue
                idf = math.log(1 + (n - self._df[w] + 0.5) / (self._df[w] + 0.5))
                score += idf * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * dl / avg))
            if score > 0:
                scored.append((score, sid))
        scored.sort(key=lambda x: (-x[0], x[1]))
        out, per = [], Counter()
        for _, sid in scored:
            s = self.sentences[sid]
            if per[s.pid] >= per_paper:
                continue
            per[s.pid] += 1
            out.append(s)
            if len(out) >= k:
                break
        return out


class EvidencePack:
    """A numbered evidence list shown to the model: [E1], [E2], ..."""

    def __init__(self, sentences: list[Sentence], corpus: Corpus):
        self.items = sentences
        self.by_label = {f"E{i}": s for i, s in enumerate(sentences, start=1)}
        self.corpus = corpus

    def render(self) -> str:
        lines = []
        for label, s in self.by_label.items():
            p = self.corpus.papers[s.pid]
            lines.append(f"[{label}] ({p.pid}, {p.year or 'n.d.'}, \"{p.title[:70]}\") {s.text}")
        return "\n".join(lines)

    def resolve(self, label: str) -> Sentence | None:
        label = str(label).strip().strip("[]")
        if label in self.by_label:
            return self.by_label[label]
        return self.corpus.sentences.get(label)
