"""Embeddings for Proximity (dedupe) and the already-done check.

- hash: feature-hashed stemmed unigrams+bigrams with sublinear tf, L2
  normalised. No model, deterministic, good enough for near-duplicate
  detection. Default, and what the demo cassette uses.
- ollama: nomic-embed-text (or any embedding model) on your machine.
- fastembed: bge-small-en-v1.5 via the optional fastembed package (CPU).

Model embeddings go through the cassette like any other call.
"""

from __future__ import annotations

import hashlib
import math

from .literature.corpus import content_words, stem

DIM = 1024


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def _hash_vec(text: str) -> list[float]:
    words = [stem(w) for w in content_words(text)]
    feats = words + [a + "_" + b for a, b in zip(words, words[1:])]
    v = [0.0] * DIM
    counts: dict[str, int] = {}
    for f in feats:
        counts[f] = counts.get(f, 0) + 1
    for f, c in counts.items():
        h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "big")
        v[h % DIM] += (1 if (h >> 63) & 1 else -1) * (1 + math.log(c)) * (1.0 if "_" not in f else 0.7)
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


class Embedder:
    def __init__(self, kind: str, gw=None, model: str = ""):
        self.kind = kind
        self.gw = gw
        self.model = model
        self._fe = None

    async def embed(self, texts: list[str]) -> list[list[float]]:
        texts = [str(t) for t in texts]
        if self.kind == "hash":
            return [_hash_vec(t) for t in texts]
        if self.kind == "ollama":
            return await self._ollama(texts)
        if self.kind == "fastembed":
            return self._fastembed(texts)
        raise ValueError(f"unknown embedder {self.kind}")

    async def _ollama(self, texts: list[str]) -> list[list[float]]:
        from .safety.taint import safe_url

        gw = self.gw
        key_req = {"model": self.model, "input": texts}
        if gw.mode == "replay":
            return gw.cassette.lookup("embed", key_req)["vectors"]
        url = safe_url("ollama.embed", fmt={"OLLAMA_HOST": gw.s.get("OLLAMA_HOST", "http://127.0.0.1:11434")})
        r = await gw.client.post(url, json=key_req, timeout=120)
        r.raise_for_status()
        vecs = r.json()["embeddings"]
        vecs = [[x / (math.sqrt(sum(y * y for y in v)) or 1) for x in v] for v in vecs]
        gw.cassette.record("embed", key_req, {"vectors": vecs})
        return vecs

    def _fastembed(self, texts: list[str]) -> list[list[float]]:
        if self._fe is None:
            from fastembed import TextEmbedding  # optional dependency

            self._fe = TextEmbedding(self.model or "BAAI/bge-small-en-v1.5")
        return [list(map(float, v)) for v in self._fe.embed(texts)]
