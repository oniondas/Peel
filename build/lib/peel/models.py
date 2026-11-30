from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Status = Literal["active", "duplicate", "vetoed", "ungrounded", "already_done", "retired"]


class Claim(BaseModel):
    text: str
    cite: str = ""
    quote: str = ""
    status: Literal["pending", "grounded", "struck"] = "pending"
    reason: str = ""
    sid: str = ""  # resolved sentence id
    pid: str = ""


class Review(BaseModel):
    critic: str
    scores: dict[str, int]
    verdict: Literal["accept", "revise", "reject"] = "revise"
    concern: str = ""
    strength: str = ""


class KillTest(BaseModel):
    experiment: str
    falsified_if: str
    cost_usd: float
    time_hours: float
    resources: str = ""
    why_cheapest: str = ""


class AlreadyDone(BaseModel):
    verdict: Literal["novel", "partially", "already_published"] = "novel"
    pid: str = ""
    title: str = ""
    similarity: float = 0.0
    quote: str = ""
    quote_verified: bool = False
    explanation: str = ""


class Hypothesis(BaseModel):
    hid: str
    title: str
    statement: str
    mechanism: str = ""
    prediction: str = ""
    claims: list[Claim] = Field(default_factory=list)
    origin: str = "generate"
    parents: list[str] = Field(default_factory=list)
    born_round: int = 1
    elo: float = 1200.0
    wins: int = 0
    losses: int = 0
    elo_history: list[list[float]] = Field(default_factory=list)  # [match_no, elo]
    reviews: list[Review] = Field(default_factory=list)
    status: Status = "active"
    killed_by: str = ""
    dup_of: str = ""
    killtest: KillTest | None = None
    already_done: AlreadyDone | None = None

    @property
    def grounded(self) -> list[Claim]:
        return [c for c in self.claims if c.status == "grounded"]

    @property
    def struck(self) -> list[Claim]:
        return [c for c in self.claims if c.status == "struck"]

    def card(self, show_struck: bool = True) -> str:
        """Text shown to judges and critics."""
        lines = [f"Title: {self.title}", f"Hypothesis: {self.statement}"]
        if self.mechanism:
            lines.append(f"Mechanism: {self.mechanism}")
        if self.prediction:
            lines.append(f"Testable prediction: {self.prediction}")
        for c in self.claims:
            if c.status == "grounded":
                lines.append(f"- Supported premise [{c.sid}]: {c.text}")
            elif show_struck and c.status == "struck":
                lines.append(f"- STRUCK premise (no valid citation): {c.text}")
        return "\n".join(lines)


class Match(BaseModel):
    mid: int
    round: int
    a: str
    b: str
    shown_first: str
    mode: Literal["debate", "compare"]
    winner: str
    rationale: str = ""
    debate: str = ""
    decisive: str = ""
    elo_a: tuple[float, float] = (0, 0)
    elo_b: tuple[float, float] = (0, 0)
