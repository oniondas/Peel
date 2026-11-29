from peel.agents.grounding import check_claim
from peel.literature.corpus import Corpus, EvidencePack
from peel.literature.sources import Paper
from peel.models import Claim

ABS = ("Sparse autoencoders decompose activations into features. We show that seemingly monosemantic features "
       "fail to fire where they should, and instead get absorbed into their children features.")


def pack():
    c = Corpus()
    c.add(Paper("arXiv:2409.14507", "A is for Absorption", ABS, ["D. Chanin"], 2024, "", "arxiv"))
    return EvidencePack(c.search("features absorbed children fire", k=5), c)


def test_verbatim_quote_grounds():
    p = pack()
    label = next(k for k, s in p.by_label.items() if "absorbed" in s.text)
    c = check_claim(Claim(text="Monosemantic-looking features fail to fire and get absorbed into child features",
                          cite=label, quote="fail to fire where they should"), p)
    assert c.status == "grounded" and c.pid == "arXiv:2409.14507"


def test_fabricated_quote_is_struck():
    p = pack()
    c = check_claim(Claim(text="Absorption vanishes at large widths", cite="E1", quote="absorption vanishes at large widths entirely"), p)
    assert c.status == "struck" and "not in the cited sentence" in c.reason


def test_missing_or_bogus_citation_is_struck():
    p = pack()
    assert check_claim(Claim(text="x y z", cite="", quote=""), p).reason == "no citation"
    assert "does not exist" in check_claim(Claim(text="x", cite="E99", quote="a b c d e f"), p).reason


def test_real_quote_but_unrelated_claim_is_struck():
    p = pack()
    label = next(k for k, s in p.by_label.items() if "absorbed" in s.text)
    c = check_claim(Claim(text="Transformers trained on code learn arithmetic circuits", cite=label,
                          quote="fail to fire where they should"), p)
    assert c.status == "struck"
