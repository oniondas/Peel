"""The two-stage duplicate check: similarity shortlists earlier ideas, a judge decides."""

import asyncio

from conftest import demo_cfg, make_night

from peel.models import Hypothesis
from peel.pipeline import SEMANTIC_SHORTLIST


def _night(workdir, verdicts):
    n = make_night(workdir, cfg=demo_cfg(workdir))
    n.embedder_kind = "hash"
    asked = []

    async def ask_json(role, system, prompt, *, step="", **kw):
        asked.append((role, step, prompt))
        v = verdicts[step]
        if isinstance(v, Exception):
            raise v
        return {"same_as": v, "explanation": "same mechanism, reworded"}

    n.gw.ask_json = ask_json
    return n, asked


def _hyps(n, *specs):
    out = []
    for hid, title in specs:
        h = Hypothesis(hid=hid, title=title, statement=f"statement of {hid}")
        n.hyps[hid] = h
        out.append(h)
    return out


def test_a_reworded_idea_the_judge_confirms_is_set_aside(workdir):
    n, asked = _night(workdir, {"dedupe:h03": "h01"})
    h1, h2, h3 = _hyps(n, ("h01", "Graph message passing across cells"), ("h02", "Impedance spectroscopy features"),
                       ("h03", "Relational learning over battery cells"))
    lo = SEMANTIC_SHORTLIST["hash"]
    n._sim = {frozenset(("h01", "h03")): lo + 0.1, frozenset(("h02", "h03")): lo - 0.1, frozenset(("h01", "h02")): 0.0}
    asyncio.run(n._semantic_dedupe([h3]))
    assert h3.status == "duplicate" and h3.dup_of == "h01"
    assert "reworded" in h3.killed_by
    # only the shortlisted earlier idea is shown to the judge, and the call runs as a strong role
    role, step, prompt = asked[0]
    assert role == "already_done" and step == "dedupe:h03"
    assert 'id="h01"' in prompt and 'id="h02"' not in prompt


def test_a_different_mechanism_stays_and_an_unlisted_answer_is_ignored(workdir):
    n, _ = _night(workdir, {"dedupe:h02": "none", "dedupe:h03": "h99"})
    h1, h2, h3 = _hyps(n, ("h01", "a"), ("h02", "b"), ("h03", "c"))
    n._sim = {frozenset(p): 0.9 for p in (("h01", "h02"), ("h01", "h03"), ("h02", "h03"))}
    asyncio.run(n._semantic_dedupe([h2, h3]))
    assert h2.status == h3.status == "active"


def test_a_duplicate_of_a_duplicate_points_at_the_original(workdir):
    n, _ = _night(workdir, {"dedupe:h02": "h01", "dedupe:h03": "h02"})
    h1, h2, h3 = _hyps(n, ("h01", "a"), ("h02", "b"), ("h03", "c"))
    n._sim = {frozenset(p): 0.9 for p in (("h01", "h02"), ("h01", "h03"), ("h02", "h03"))}
    asyncio.run(n._semantic_dedupe([h2, h3]))
    assert h2.dup_of == "h01" and h3.dup_of == "h01"


def test_a_failed_check_keeps_the_idea_and_says_so(workdir):
    n, _ = _night(workdir, {"dedupe:h02": ValueError("bad json")})
    h1, h2 = _hyps(n, ("h01", "a"), ("h02", "b"))
    n._sim = {frozenset(("h01", "h02")): 0.9}
    asyncio.run(n._semantic_dedupe([h2]))
    assert h2.status == "active"
    assert any("duplicate check failed" in x for x in n.notes)


def test_no_shortlist_means_no_calls(workdir):
    n, asked = _night(workdir, {})
    h1, h2 = _hyps(n, ("h01", "Sparse autoencoders"), ("h02", "Battery impedance"))
    n._sim = {frozenset(("h01", "h02")): 0.01}
    asyncio.run(n._semantic_dedupe([h2]))
    assert not asked and h2.status == "active"
