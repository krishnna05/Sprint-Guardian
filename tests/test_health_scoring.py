from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.health import inspect_sprint
from app.demo import app
from app.integrations.mock_jira import AS_OF, MockJira

TODAY = AS_OF.date()
BASE = MockJira().search(scope="active").issues[0]


def ticket(key, **fields):
    return BASE.model_copy(update={"key": key, "updated_at": AS_OF, **fields})


def inspect(*issues, days_left=3):
    return inspect_sprint(list(issues), as_of=AS_OF, sprint_end=TODAY + timedelta(days=days_left))


def test_one_penalty_per_issue_and_stable_order():
    issues = [
        ticket("A", reopened=True),
        ticket("B", assignee_id=None, due_date=TODAY - timedelta(days=1)),
        ticket("C", status="Done", assignee_id=None),
        ticket("D", due_date=TODAY),
    ]
    report = inspect(*issues)
    assert report == inspect(*reversed(issues))
    assert report.completed == 1
    assert report.score == 62.5
    assert [f.issue_key for f in report.findings] == ["B", "A"]
    assert report.risk_counts == {"reopened": 1, "unassigned": 1, "overdue": 1}


@pytest.mark.parametrize(
    ("status", "code"),
    [
        ("Testing", "stale_testing"),
        ("In Review", "stale_review"),
        ("To Do", "stale"),
    ],
)
def test_stale_threshold(status, code):
    cutoff = AS_OF - timedelta(days=3)
    assert inspect(ticket("A", status=status, updated_at=cutoff)).risk_counts == {code: 1}
    assert (
        inspect(ticket("A", status=status, updated_at=cutoff + timedelta(seconds=1))).score == 100
    )


def test_dependency_and_sprint_boundary():
    report = inspect(ticket("A"), ticket("B", status="Blocked", blocked_by="A"), days_left=2)
    assert report.risk_counts == {"blocks_work": 1, "blocked": 1, "sprint_end": 1}
    assert report.score == 0
    assert inspect(ticket("A"), ticket("B", status="Done", blocked_by="A")).score == 100


def test_invalid_and_empty_snapshots():
    assert inspect().score is None
    with pytest.raises(ValueError):
        inspect(ticket("A"), ticket("A"))
    with pytest.raises(ValueError):
        inspect(ticket("A"), ticket("B", sprint_id=99))


def test_health_api():
    with TestClient(app) as client:
        path = "/demo/sprint/health"
        report = client.get(path).json()
        assert report["total"] == 50 and report["completed"] == 15
        assert report["risk_counts"]["blocked"] == 5
        assert report["risk_counts"]["unassigned"] == 5
        assert report["risk_counts"]["overdue"] == 3
        assert client.get(path + "?stale_days=0").status_code == 422
