"""Standalone offline API: python -m uvicorn app.demo:app"""

from datetime import datetime
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query

from app.analysis import Analysis, analyze
from app.core.allocation import Plan, plan_sprint
from app.core.health import SprintHealth, inspect_sprint
from app.core.ownership import Recommendation, recommend
from app.integrations.jira import Issue, IssuePage, JiraReader, Scope
from app.integrations.mock_jira import AS_OF, SPRINT_END, MockJira, demo_candidates

router = APIRouter(prefix="/demo", tags=["Synthetic Jira"])


@lru_cache(maxsize=1)
def demo_reader() -> JiraReader:
    return MockJira()


class DemoPage(IssuePage):
    synthetic: bool = True
    as_of: datetime = AS_OF


@router.get("/issues")
def list_issues(
    reader: Annotated[JiraReader, Depends(demo_reader)],
    scope: Scope | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> DemoPage:
    page = reader.search(scope=scope, offset=offset, limit=limit)
    return DemoPage(**page.model_dump())


def _snapshot(reader: JiraReader, scope: Scope) -> list[Issue]:
    rows = []
    offset = 0
    while offset is not None:
        page = reader.search(scope=scope, offset=offset, limit=100)
        rows.extend(page.issues)
        offset = page.next_offset
    return rows


@router.get("/issues/{issue_key}/owner")
def suggest_owner(
    issue_key: str, reader: Annotated[JiraReader, Depends(demo_reader)]
) -> Recommendation:
    """Explain a synthetic active-sprint recommendation without changing Jira."""
    sprint = _snapshot(reader, "active")
    issue = next((item for item in sprint if item.key == issue_key), None)
    if issue is None:
        raise HTTPException(404, "Issue outside the active demo sprint")
    if issue.status == "Done":
        raise HTTPException(409, "Completed issues cannot be reassigned")
    history = _snapshot(reader, "closed")
    return recommend(
        demo_candidates(issue, sprint, history),
        points=issue.story_points,
        current_owner=issue.assignee_id,
        blocked=bool(issue.blocked_by),
    )


@router.get("/issues/{issue_key}/analysis")
def ticket_analysis(issue_key: str) -> Analysis:
    """Read a validated local analysis or return rules. Never invokes the CLI."""
    try:
        return analyze(issue_key)
    except KeyError as exc:
        raise HTTPException(404, "No active demo finding for this issue") from exc


@router.get("/balance")
def balance(reader: Annotated[JiraReader, Depends(demo_reader)]) -> Plan:
    """Preview the active sprint assuming all proposed transfers are approved."""
    sprint = _snapshot(reader, "active")
    history = _snapshot(reader, "closed")
    return plan_sprint(sprint, demo_candidates(None, sprint, []),
                       lambda issue: demo_candidates(issue, [], history))


@router.get("/sprint/health")
def sprint_health(
    reader: Annotated[JiraReader, Depends(demo_reader)],
    stale_days: int = Query(3, ge=1, le=365),
) -> SprintHealth:
    """Synthetic snapshot. Average 100 per healthy or done issue, 50 per medium,
    and 0 per high risk issue. Only the worst risk counts for each issue.
    """
    return inspect_sprint(_snapshot(reader, "active"), as_of=AS_OF,
                          sprint_end=SPRINT_END, stale_days=stale_days)


app = FastAPI(title="Sprint Guardian Offline Demo")
app.include_router(router)
