"""Deterministic greedy planning over a single sprint snapshot."""

from collections.abc import Callable
from dataclasses import dataclass, replace

from app.core.ownership import Candidate, recommend
from app.integrations.jira import Issue

WIP = {"In Progress", "In Review", "Testing"}


@dataclass
class Load:
    wip: int
    wip_limit: int
    points: float | None
    capacity: float

    @property
    def over_capacity(self) -> bool:
        return self.points is not None and self.points > self.capacity


@dataclass
class Move:
    issue_key: str
    current_owner: str | None
    proposed_owner: str
    reason: str
    confidence: str
    score: int
    evidence: dict[str, int]
    decision: str = "pending_approval"


@dataclass
class Plan:
    before: dict[str, Load]
    projected: dict[str, Load]
    moves: list[Move]
    manual_review: list[str]
    remaining_overload: list[str]


def plan_sprint(
    issues: list[Issue], roster: list[Candidate], profiles: Callable[[Issue], list[Candidate]]
) -> Plan:
    """Roster includes all work. Profiles supply issue-specific ownership signals."""
    if len({i.key for i in issues}) != len(issues):
        raise ValueError("Duplicate sprint issue")
    if len({i.sprint_id for i in issues}) > 1 or any(
        i.scope != "active" or i.sprint_id is None for i in issues
    ):
        raise ValueError("Expected one active sprint")
    members = {c.account_id: c for c in roster}
    if len(members) != len(roster):
        raise ValueError("Duplicate team member")
    before = {c.account_id: Load(c.wip, c.wip_limit, c.assigned_points, c.capacity) for c in roster}
    loads = {key: replace(value) for key, value in before.items()}
    moves = []
    review = []

    # Relieve WIP first, then excess points, then fill unowned work by priority.
    def order(issue: Issue):
        phase = 2 if not issue.assignee_id else int(issue.status == "To Do")
        priority = {"High": 0, "Medium": 1, "Low": 2}.get(issue.priority or "", 3)
        return phase, priority, -(issue.story_points or 0), issue.key

    for issue in sorted(issues, key=order):
        if issue.status not in {"To Do", "In Progress"} or issue.blocked_by:
            continue
        source = loads.get(issue.assignee_id) if issue.assignee_id else None
        active = int(issue.status in WIP)
        reason = "unassigned"
        if issue.assignee_id:
            if source is None:
                review.append(issue.key)
                continue
            if active and source.wip > source.wip_limit:
                reason = "wip_limit"
            elif not active and source.over_capacity:
                reason = "over_capacity"
            else:
                continue

        candidates = []
        for profile in profiles(issue):
            if profile.account_id == issue.assignee_id:
                continue
            load = loads[profile.account_id]
            member = members[profile.account_id]
            candidates.append(
                profile.model_copy(
                    update={
                        "allowed": member.allowed and profile.allowed,
                        "available": member.available and profile.available,
                        "assigned_points": load.points,
                        "capacity": load.capacity,
                        "wip": load.wip,
                        "wip_limit": load.wip_limit,
                    }
                )
            )
        points = issue.story_points
        result = recommend(candidates, points=points)
        if result.proposed_owner is None or points is None:
            review.append(issue.key)
            continue
        target = loads[result.proposed_owner]
        if target.points is None:
            raise ValueError("Cannot allocate work to an owner with unknown load")
        target.points += points
        target.wip += active
        if source:
            source.wip -= active
            if source.points is not None:
                source.points -= points
        best = result.candidates[0]
        moves.append(
            Move(
                issue.key,
                issue.assignee_id,
                best.account_id,
                reason,
                result.confidence,
                best.score,
                best.evidence,
            )
        )

    remaining = sorted(
        key for key, load in loads.items() if load.wip > load.wip_limit or load.over_capacity
    )
    return Plan(before, loads, moves, sorted(review), remaining)
