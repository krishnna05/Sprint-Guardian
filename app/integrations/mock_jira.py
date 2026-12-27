"""Repeatable demo snapshot. Dates are relative to AS_OF, never wall time."""

from datetime import UTC, datetime, timedelta
from random import Random

from app.integrations.jira import Issue, IssuePage, Scope

AS_OF = datetime(2026, 6, 10, 12, tzinfo=UTC)
COMPONENTS = ("Search", "Identity", "Billing", "Notifications", "Reporting")
FEATURES = ("exports", "preferences", "filters", "history", "permissions",
            "webhooks", "imports", "templates", "alerts", "scheduled jobs")
TASKS = (
    "Fix timeouts in", "Add audit events for", "Improve validation for",
    "Document", "Test retries for", "Measure latency of", "Handle duplicates in",
    "Add keyboard navigation to", "Review error messages for", "Cache results for",
)


def _generate():
    rng = Random(42)
    for index in range(500):
        component = COMPONENTS[index % 5]
        feature = FEATURES[index // 5 % 10]
        task = TASKS[(index // 50 + index % 5) % 10]
        owner = f"demo-{rng.randint(1, 10):02}"
        blocker = None
        points = rng.choice((1, 2, 3, 5, 8))
        if index < 350:
            scope, sprint, status = "closed", 17 + index // 50, "Done"
            age = (24 - sprint) * 14 + rng.randrange(14)
        elif index < 400:
            scope, sprint = "active", 24
            position = (index - 350) // 5
            status = ("In Progress", "Blocked", "To Do", "In Review", "Testing",
                      "Done", "In Progress", "To Do", "Done", "Done")[position]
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
            key=f"ENG-{index + 1}", summary=f"{component}: {task} {feature}",
            component=component, priority=rng.choice(("High", "Medium", "Low")),
            status=status, assignee_id=owner, story_points=points,
            updated_at=AS_OF - timedelta(days=age), scope=scope,
            sprint_id=sprint, blocked_by=blocker,
        )


class MockJira:
    def __init__(self):
        self._issues = tuple(_generate())

    def search(
        self, *, scope: Scope | None = None, offset: int = 0, limit: int = 50
    ) -> IssuePage:
        if offset < 0 or not 1 <= limit <= 100:
            raise ValueError("Invalid page bounds")
        rows = self._issues
        if scope is not None:
            rows = tuple(issue for issue in rows if issue.scope == scope)
        end = offset + limit
        return IssuePage(total=len(rows), next_offset=end if end < len(rows) else None,
                         issues=list(rows[offset:end]))
