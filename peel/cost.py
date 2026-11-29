"""Cost meter: one place where every token is counted and priced.

Metered calls (pay-per-token APIs) count against the nightly rupee cap,
which is checked before each call (with a pessimistic estimate) and after
(with the real usage). Subscription CLIs and local models are shown but
not billed against the cap.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field

# USD per 1M tokens (input, output). Free tiers and local models are 0.
PRICES: dict[str, tuple[float, float]] = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "gemini-2.5-flash": (0.0, 0.0),  # free tier
    "gemini-2.5-pro": (0.0, 0.0),  # free tier (rate-limited)
}
FREE_SUFFIXES = (":free",)


class BudgetExceeded(RuntimeError):
    pass


def price_for(model: str) -> tuple[float, float]:
    if model.endswith(FREE_SUFFIXES):
        return (0.0, 0.0)
    return PRICES.get(model, (0.0, 0.0))


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


@dataclass
class Line:
    provider: str
    model: str
    billing: str  # metered | subscription | local | free | replay
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    usd: float = 0.0
    notional_usd: float = 0.0


@dataclass
class CostMeter:
    cap_inr: float = 5.0
    usd_inr: float = 88.0
    lines: dict[str, Line] = field(default_factory=dict)
    reserved_usd: float = 0.0  # worst case of metered calls in flight
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def metered_usd(self) -> float:
        return sum(l.usd for l in self.lines.values())

    @property
    def metered_inr(self) -> float:
        return self.metered_usd * self.usd_inr

    def preflight(self, billing: str, model: str, prompt_chars: int, max_tokens: int) -> float:
        """Check the worst case of the next call against the cap and reserve it.
        Returns the reservation, to pass to release()."""
        if billing != "metered":
            return 0.0
        pin, pout = price_for(model)
        if (pin, pout) == (0.0, 0.0):
            raise BudgetExceeded(
                f"no price known for metered model {model}; add it to PRICES in peel/cost.py "
                f"or use a :free model, so the ₹{self.cap_inr:g} cap can be enforced"
            )
        est = (prompt_chars / 4 * pin + max_tokens * pout) / 1e6
        with self._lock:
            # Count calls already in flight, so parallel agents can't each
            # pass the check and then overshoot the cap together.
            if (self.metered_usd + self.reserved_usd + est) * self.usd_inr > self.cap_inr:
                raise BudgetExceeded(
                    f"next {model} call could cost up to ₹{est * self.usd_inr:.2f}; "
                    f"spent ₹{self.metered_inr:.2f} (₹{self.reserved_usd * self.usd_inr:.2f} more in flight) "
                    f"of ₹{self.cap_inr:g} cap"
                )
            self.reserved_usd += est
        return est

    def release(self, est: float) -> None:
        """Drop a reservation once its call has finished or failed."""
        if est:
            with self._lock:
                self.reserved_usd = max(0.0, self.reserved_usd - est)

    def add(self, provider: str, model: str, billing: str, inp: int, out: int, notional_usd: float | None = None) -> float:
        pin, pout = price_for(model)
        usd = (inp * pin + out * pout) / 1e6
        with self._lock:
            key = f"{provider}:{model}:{billing}"
            line = self.lines.setdefault(key, Line(provider, model, billing))
            line.calls += 1
            line.input_tokens += inp
            line.output_tokens += out
            if billing == "metered":
                line.usd += usd
            line.notional_usd += notional_usd if notional_usd is not None else usd
        if self.metered_inr > self.cap_inr:
            raise BudgetExceeded(f"spent ₹{self.metered_inr:.2f}, over the ₹{self.cap_inr:g} cap")
        return usd

    def summary(self) -> dict:
        lines = [vars(l).copy() for l in self.lines.values()]
        for l in lines:
            l["inr"] = round(l["usd"] * self.usd_inr, 4)
            l["notional_inr"] = round(l["notional_usd"] * self.usd_inr, 4)
        return {
            "cap_inr": self.cap_inr,
            "metered_inr": round(self.metered_inr, 4),
            "metered_usd": round(self.metered_usd, 6),
            "usd_inr": self.usd_inr,
            "calls": sum(l.calls for l in self.lines.values()),
            "input_tokens": sum(l.input_tokens for l in self.lines.values()),
            "output_tokens": sum(l.output_tokens for l in self.lines.values()),
            "subscription_notional_inr": round(
                sum(l.notional_usd for l in self.lines.values() if l.billing == "subscription") * self.usd_inr, 2
            ),
            "lines": lines,
        }
