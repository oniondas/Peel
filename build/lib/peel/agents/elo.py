"""Elo math and tournament pairing. Pure functions, no I/O, no model."""

from __future__ import annotations

import random

INITIAL = 1200.0
K = 32.0


def expected(ra: float, rb: float) -> float:
    """Probability that A beats B."""
    return 1.0 / (1.0 + 10 ** ((rb - ra) / 400.0))


def update(ra: float, rb: float, score_a: float, k: float = K) -> tuple[float, float]:
    """score_a: 1 win, 0 loss, 0.5 draw. Zero-sum: total rating is conserved."""
    ea = expected(ra, rb)
    delta = k * (score_a - ea)
    return round(ra + delta, 4), round(rb - delta, 4)


def pairings(ranked: list[str], played: set[frozenset], per_player: int = 2,
             similarity: dict[frozenset, float] | None = None) -> list[tuple[str, str]]:
    """Swiss-style: each player meets near-ranked opponents it hasn't met.
    When ``similarity`` is given, a similar opponent within the window is
    preferred (the paper's proximity-guided matching). Deterministic."""
    count = {h: 0 for h in ranked}
    out: list[tuple[str, str]] = []
    seen = set(played)
    for i, a in enumerate(ranked):
        window = ranked[i + 1 : i + 5]
        if similarity:
            window = sorted(window, key=lambda b: (-similarity.get(frozenset((a, b)), 0.0), ranked.index(b)))
        for b in window:
            if count[a] >= per_player:
                break
            pair = frozenset((a, b))
            if pair in seen or count[b] >= per_player:
                continue
            seen.add(pair)
            out.append((a, b))
            count[a] += 1
            count[b] += 1
    return out


def presentation_order(a: str, b: str, seed: str, mid: int) -> tuple[str, str]:
    """Randomise which hypothesis is shown first, to cancel position bias,
    reproducibly."""
    rng = random.Random(f"{seed}:{mid}:{a}:{b}")
    return (a, b) if rng.random() < 0.5 else (b, a)
