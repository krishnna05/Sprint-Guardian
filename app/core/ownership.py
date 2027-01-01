"""Rank one issue at a time. Scores never authorize a write."""

from dataclasses import dataclass
from math import isfinite
from typing import Literal

from pydantic import BaseModel, Field


class Candidate(BaseModel):
    """Load excludes the issue under review, including for its current owner."""

    account_id: str = Field(min_length=1)
    allowed: bool = False
    available: bool = False
    wip: int = Field(ge=0)
    wip_limit: int = Field(ge=0)
    assigned_points: float | None = Field(ge=0, allow_inf_nan=False)
    capacity: float = Field(ge=0, allow_inf_nan=False)
    component: bool = False
    label: bool = False
    skill: bool = False
    recent_work: bool = False
    activity: bool = False
    backup: bool = False
    routing_rule: bool = False
    can_unblock: bool = False


@dataclass
class Assessment:
    account_id: str
    score: int
    evidence: dict[str, int]
    blockers: list[str]


@dataclass
class Recommendation:
    proposed_owner: str | None
    confidence: Literal["low", "medium", "high"]
    decision: Literal["pending_approval", "keep_owner", "manual_review"]
    candidates: list[Assessment]


def assess(
    candidate: Candidate, points: float | None, blocked: bool, weak_description: bool
) -> Assessment:
    c = candidate
    evidence = {}
    blockers = []
    for signal, weight in (
        ("component", 4),
        ("label", 3),
        ("skill", 3),
        ("recent_work", 2),
        ("activity", 2),
        ("backup", 1),
    ):
        if getattr(c, signal):
            evidence[signal] = weight

    unknown = points is None or c.assigned_points is None
    for reason, applies, penalty in (
        ("not_allowed", not c.allowed, -5),
        ("unavailable", not c.available, -4),
        ("wip_limit", c.wip >= c.wip_limit, -4),
        ("unknown_estimate", unknown, 0),
        (
            "over_capacity",
            points is not None
            and c.assigned_points is not None
            and c.assigned_points + points > c.capacity,
            -3,
        ),
    ):
        if applies:
            blockers.append(reason)
            evidence[reason] = penalty

    if not (c.component or c.label or c.backup or c.routing_rule):
        evidence["outside_map"] = -3
    if blocked and not c.can_unblock:
        evidence["cannot_unblock"] = -2
    if weak_description:
        evidence["weak_description"] = -2
    return Assessment(c.account_id, sum(evidence.values()), evidence, blockers)


def recommend(
    candidates: list[Candidate],
    *,
    points: float | None,
    current_owner: str | None = None,
    blocked: bool = False,
    weak_description: bool = False,
) -> Recommendation:
    if points is not None and (not isfinite(points) or points < 0):
        raise ValueError("Invalid issue estimate")
    ranked = [assess(c, points, blocked, weak_description) for c in candidates]
    ranked.sort(key=lambda row: (bool(row.blockers), -row.score, row.account_id))
    eligible = [row for row in ranked if not row.blockers]
    if not eligible:
        return Recommendation(None, "low", "manual_review", ranked)

    best = eligible[0]
    close = len(eligible) > 1 and best.score - eligible[1].score <= 1
    if close or best.score < 3 or "outside_map" in best.evidence:
        return Recommendation(None, "low", "manual_review", ranked)
    risk = any(value < 0 for value in best.evidence.values())
    confidence: Literal["high", "medium"] = "high" if best.score >= 6 and not risk else "medium"
    action: Literal["keep_owner", "pending_approval"] = (
        "keep_owner" if best.account_id == current_owner else "pending_approval"
    )
    return Recommendation(best.account_id, confidence, action, ranked)
