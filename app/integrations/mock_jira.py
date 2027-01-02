"""Repeatable demo snapshot. Dates are relative to AS_OF, never wall time."""

from datetime import UTC, datetime, timedelta
from random import Random

from app.core.allocation import WIP
from app.core.ownership import Candidate
from app.integrations.jira import Issue, IssuePage, Scope

AS_OF = datetime(2026, 6, 10, 12, tzinfo=UTC)
SPRINT_END = AS_OF.date() + timedelta(days=2)
COMPONENTS = ("Search", "Identity", "Billing", "Notifications", "Reporting")
FEATURES = (
    "exports",
    "preferences",
    "filters",
    "history",
    "permissions",
    "webhooks",
    "imports",
    "templates",
    "alerts",
    "scheduled jobs",
)
TASKS = (
    "Fix timeouts in",
    "Add audit events for",
    "Improve validation for",
    "Document",
    "Test retries for",
    "Measure latency of",
    "Handle duplicates in",
    "Add keyboard navigation to",
    "Review error messages for",
    "Cache results for",
)


def _generate():
    rng = Random(42)
    for index in range(500):
        component = COMPONENTS[index % 5]
        feature = FEATURES[index // 5 % 10]
        task = TASKS[(index // 50 + index % 5) % 10]
        scope: Scope
        owner: str | None = f"demo-{rng.randint(1, 10):02}"
        blocker = None
        points: int | None = rng.choice((1, 2, 3, 5, 8))
        if index < 350:
            scope, sprint, status = "closed", 17 + index // 50, "Done"
            age = (24 - sprint) * 14 + rng.randrange(14)
        elif index < 400:
            scope, sprint = "active", 24
            position = (index - 350) // 5
            status = (
                "In Progress",
                "Blocked",
                "To Do",
                "In Review",
                "Testing",
                "Done",
                "In Progress",
                "To Do",
                "Done",
                "Done",
            )[position]
            age = rng.randrange(8)
            if status == "Blocked":
                blocker = f"ENG-{index + 1 - len(COMPONENTS)}"
                age = 5
            if position == 2:
                owner = None
            elif position == 0:
                owner = "demo-01"
        else:
            scope, sprint, status = "backlog", None, "To Do"
            age = rng.randrange(90)
            if index % 3:
                owner = None
            if index % 4 == 0:
                points = None
        yield Issue(
            key=f"ENG-{index + 1}",
            summary=f"{component}: {task} {feature}",
            components=(component,),
            priority=rng.choice(("High", "Medium", "Low")),
            status=status,
            assignee_id=owner,
            story_points=points,
            updated_at=AS_OF - timedelta(days=age),
            scope=scope,
            sprint_id=sprint,
            blocked_by=blocker,
            due_date=AS_OF.date() - timedelta(days=1) if index in {355, 366, 383} else None,
            reopened=index in {380, 382},
        )


def demo_candidates(
    issue: Issue | None, sprint: list[Issue], history: list[Issue]
) -> list[Candidate]:
    """Pass None to include every issue in the starting workload."""
    candidates = []
    for index in range(10):
        account = f"demo-{index + 1:02}"
        owns_area = issue is not None and COMPONENTS[index % len(COMPONENTS)] == issue.component
        assigned = [
            item
            for item in sprint
            if item.assignee_id == account and (issue is None or item.key != issue.key)
        ]
        estimates = [item.story_points for item in assigned]
        candidates.append(
            Candidate(
                account_id=account,
                allowed=index != 9,
                available=index != 8,
                wip=sum(item.status in WIP for item in assigned),
                wip_limit=4,
                assigned_points=None
                if None in estimates
                else sum(p for p in estimates if p is not None),
                capacity=32,
                component=owns_area and index < 5,
                backup=owns_area and index >= 5,
                skill=owns_area,
                recent_work=issue is not None
                and issue.sprint_id is not None
                and any(
                    item.assignee_id == account
                    and item.component == issue.component
                    and item.sprint_id == issue.sprint_id - 1
                    for item in history
                ),
                can_unblock=issue is not None
                and any(item.key == issue.blocked_by for item in assigned),
            )
        )
    return candidates


class MockJira:
    def __init__(self):
        self._issues = tuple(_generate())

    def search(self, *, scope: Scope | None = None, offset: int = 0, limit: int = 50) -> IssuePage:
        if offset < 0 or not 1 <= limit <= 100:
            raise ValueError("Invalid page bounds")
        rows = self._issues
        if scope is not None:
            rows = tuple(issue for issue in rows if issue.scope == scope)
        end = offset + limit
        return IssuePage(
            total=len(rows),
            next_offset=end if end < len(rows) else None,
            issues=list(rows[offset:end]),
        )
