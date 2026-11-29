"""Sanity checks for the benchmark's statistics (no network, no model)."""

import math

import pytest

pytest.importorskip("matplotlib")
pytest.importorskip("scipy")

from bench.analyze import bradley_terry, fleiss_kappa, kendall, kripp_alpha_ordinal, roc  # noqa: E402
from bench.probes import SHOULD_PASS, perturb  # noqa: E402
from peel.agents.grounding import check_claim  # noqa: E402
from peel.literature.corpus import Corpus, EvidencePack  # noqa: E402
from peel.literature.sources import Paper  # noqa: E402
from peel.models import Claim  # noqa: E402


def test_kripp_alpha_perfect_and_random():
    assert kripp_alpha_ordinal([[1, 1, 1], [3, 3, 3], [5, 5, 5]]) == pytest.approx(1.0)
    assert kripp_alpha_ordinal([[1, 5], [5, 1], [1, 5], [5, 1]]) < 0


def test_bradley_terry_orders_by_wins():
    rows = [{"first": "a", "second": "b", "winner": "a"}] * 8 + [{"first": "b", "second": "c", "winner": "b"}] * 8 \
        + [{"first": "a", "second": "c", "winner": "a"}] * 8
    s = bradley_terry(rows, ["a", "b", "c"])
    assert s["a"] > s["b"] > s["c"]


def test_kendall_and_fleiss():
    assert kendall(["a", "b", "c", "d"], ["a", "b", "c", "d"]) == pytest.approx(1)
    assert kendall(["a", "b", "c", "d"], ["d", "c", "b", "a"]) == pytest.approx(-1)
    assert fleiss_kappa([[3, 0, 0], [0, 3, 0], [0, 0, 3]]) == pytest.approx(1)


def test_roc_auc_separable():
    _, _, auc = roc([0.9, 0.8, 0.95], [0.1, 0.2, 0.3])
    assert auc == pytest.approx(1)


def test_grounding_perturbations_behave():
    import random

    c = Corpus()
    c.add(Paper("arXiv:1", "T", "Sparse autoencoders split broad features into many narrow child latents during training. "
                "Absorption happens when a parent latent stops firing on tokens a child latent covers.", [], 2024, "", "arxiv"))
    pack = EvidencePack(list(c.sentences.values()), c)
    good = check_claim(Claim(text="Sparse autoencoders split broad features into narrow child latents",
                             cite="E1", quote="split broad features into many narrow child latents"), pack)
    other = Claim(text="Learning rate warmup stabilises transformer optimisation", cite="E2", quote="a parent latent stops firing on tokens")
    assert good.status == "grounded"
    for kind, pc in perturb(good, pack, other, random.Random(1)).items():
        got = check_claim(pc, pack).status
        assert (got == "grounded") == (kind in SHOULD_PASS), kind
    assert not math.isnan(1.0)
