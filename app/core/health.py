"""Read-only delivery risk analysis for a single active sprint."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

from app.integrations.jira import Issue


@dataclass
class Risk:
    code: str
    severity: Literal["high", "medium"]
    evidence: str
    next_action: str


@dataclass
class Finding:
    issue_key: str
    status: str
    owner: str | None
    severity: str
    risks: list[Risk]


@dataclass
class SprintHealth:
    sprint_id: int | None
    as_of: datetime
    sprint_end: date
    total: int
    completed: int
    score: float | None
    risk_counts: dict[str, int]
    findings: list[Finding]


def inspect_sprint(
    issues: list[Issue], *, as_of: datetime, sprint_end: date, stale_days: int = 3
) -> SprintHealth:
    """Each issue contributes 100 healthy/completed, 50 medium or 0 high. Average once."""
    if stale_days < 1 or as_of.utcoffset() is None:
        raise ValueError("Expected a positive stale threshold and timezone-aware snapshot")
    if len({i.key for i in issues}) != len(issues):
        raise ValueError("Duplicate issue")
    ids = {i.sprint_id for i in issues}
    if None in ids or len(ids) > 1 or any(i.scope != "active" for i in issues):
        raise ValueError("Expected one active sprint")

    open_work = {i.key: i for i in issues if i.status not in {"Done", "Closed", "Resolved"}}
    dependents = defaultdict(list)
    for issue in open_work.values():
        if issue.blocked_by:
            dependents[issue.blocked_by].append(issue.key)

    findings = []
    counts: Counter[str] = Counter()
    penalty = 0
    today = as_of.date()
    for issue in open_work.values():
        risks = []
        if issue.status in {"Blocked", "On Hold"} or issue.blocked_by:
            risks.append(
                Risk(
                    "blocked",
                    "high",
                    issue.blocked_by or issue.status,
                    "Confirm the dependency owner and unblock date.",
                )
            )
        if issue.due_date and issue.due_date < today:
            risks.append(
                Risk(
                    "overdue",
                    "high",
                    f"Due {issue.due_date}",
                    "Agree on a recovery date with the delivery lead.",
                )
            )
        if not issue.assignee_id:
            risks.append(
                Risk("unassigned", "high", "No assignee", "Ask the team lead to approve an owner.")
            )
        if issue.key in dependents:
            risks.append(
                Risk(
                    "blocks_work",
                    "high",
                    ", ".join(sorted(dependents[issue.key])),
                    "Prioritize this dependency to release downstream work.",
                )
            )
        if issue.reopened:
            risks.append(
                Risk(
                    "reopened",
                    "medium",
                    "Returned to active work",
                    "Recheck acceptance criteria and regression coverage.",
                )
            )
        age = as_of - issue.updated_at
        if age >= timedelta(days=stale_days):
            code, action = {
                "In Review": ("stale_review", "Request a reviewer decision."),
                "Testing": ("stale_testing", "Confirm the test result with QA."),
            }.get(issue.status, ("stale", "Request a progress update and identify blockers."))
            risks.append(Risk(code, "medium", f"{age.days} days since update", action))
        if (sprint_end - today).days <= 2 and issue.status in {"To Do", "In Progress"}:
            risks.append(
                Risk(
                    "sprint_end",
                    "medium",
                    f"Sprint ends {sprint_end}",
                    "Confirm completion or defer the remaining scope.",
                )
            )
        if risks:
            severity = "high" if any(r.severity == "high" for r in risks) else "medium"
            penalty += 100 if severity == "high" else 50
            counts.update(risk.code for risk in risks)
            findings.append(Finding(issue.key, issue.status, issue.assignee_id, severity, risks))

    findings.sort(key=lambda row: (row.severity != "high", -len(row.risks), row.issue_key))
    score = round(100 - penalty / len(issues), 1) if issues else None
    return SprintHealth(
        next(iter(ids), None),
        as_of,
        sprint_end,
        len(issues),
        len(issues) - len(open_work),
        score,
        dict(counts),
        findings,
    )
