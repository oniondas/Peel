import pytest

from peel.cost import BudgetExceeded, CostMeter


def test_preflight_blocks_a_call_that_could_cross_the_cap():
    m = CostMeter(cap_inr=5, usd_inr=88)
    m.preflight("metered", "claude-haiku-5-5", 4000, 1000)  # tiny, fine
    with pytest.raises(BudgetExceeded):
        m.preflight("metered", "claude-opus-5-5", 400_000, 4000)


def test_subscription_and_local_calls_never_count_against_the_cap():
    m = CostMeter(cap_inr=5, usd_inr=88)
    m.preflight("subscription", "claude-opus-5-5", 10**7, 10**5)
    m.add("claude-cli", "claude-opus-5-5", "subscription", 10**6, 10**5, notional_usd=6.0)
    assert m.metered_inr == 0 and m.summary()["subscription_notional_inr"] == 528.0


def test_hard_abort_after_real_usage():
    m = CostMeter(cap_inr=5, usd_inr=88)
    with pytest.raises(BudgetExceeded):
        m.add("anthropic", "claude-opus-5-5", "metered", 20_000, 2_000)  # $0.12 = ₹10.56


def test_calls_in_flight_count_against_the_cap():
    m = CostMeter(cap_inr=1, usd_inr=88)
    held = m.preflight("metered", "claude-haiku-5-5", 4000, 10_000)  # ≈ ₹0.45 worst case
    m.preflight("metered", "claude-haiku-5-5", 4000, 10_000)
    with pytest.raises(BudgetExceeded):  # a third would pass alone, not with two in flight
        m.preflight("metered", "claude-haiku-5-5", 4000, 10_000)
    m.release(held)
    m.preflight("metered", "claude-haiku-5-5", 4000, 10_000)
