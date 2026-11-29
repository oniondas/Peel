import math

from peel.agents import elo


def test_expected_is_symmetric_and_bounded():
    for ra, rb in [(1200, 1200), (1400, 1200), (1000, 1600)]:
        e = elo.expected(ra, rb)
        assert 0 < e < 1
        assert math.isclose(e + elo.expected(rb, ra), 1.0)
    assert elo.expected(1200, 1200) == 0.5
    assert math.isclose(elo.expected(1600, 1200), 1 / (1 + 10 ** (-1)))


def test_update_known_values_and_conservation():
    a, b = elo.update(1200, 1200, 1.0)
    assert (a, b) == (1216.0, 1184.0)
    a, b = elo.update(1400, 1200, 0.0)  # upset: favourite loses more
    assert a < 1400 - 16 and math.isclose(a + b, 2600)
    a, b = elo.update(1300, 1250, 0.5)
    assert math.isclose(a + b, 2550) and a < 1300


def test_underdog_gains_more_than_favourite():
    up, _ = elo.update(1100, 1300, 1.0)
    fav, _ = elo.update(1300, 1100, 1.0)
    assert up - 1100 > fav - 1300


def test_pairings_no_repeats_and_respects_cap():
    ranked = [f"h{i:02d}" for i in range(1, 9)]
    pairs = elo.pairings(ranked, set(), per_player=2)
    keys = [frozenset(p) for p in pairs]
    assert len(keys) == len(set(keys))
    counts = {h: sum(h in p for p in pairs) for h in ranked}
    assert max(counts.values()) <= 2
    again = elo.pairings(ranked, set(keys), per_player=2)
    assert not set(map(frozenset, again)) & set(keys)
    assert elo.pairings(ranked, set(), per_player=2) == pairs  # deterministic


def test_similarity_prefers_close_opponents():
    ranked = ["a", "b", "c", "d"]
    sim = {frozenset(("a", "d")): 0.9, frozenset(("a", "b")): 0.1, frozenset(("a", "c")): 0.2}
    pairs = elo.pairings(ranked, set(), per_player=1, similarity=sim)
    assert ("a", "d") in pairs


def test_presentation_order_is_reproducible_and_mixed():
    orders = [elo.presentation_order("h01", "h02", "seed", m) for m in range(40)]
    assert orders == [elo.presentation_order("h01", "h02", "seed", m) for m in range(40)]
    assert len(set(orders)) == 2
