import pytest
from fastapi.testclient import TestClient

from app.core.allocation import plan_sprint
from app.core.ownership import Candidate
from app.demo import app
from app.integrations.mock_jira import MockJira


def member(name, points=0, wip=0):
    return Candidate(
        account_id=name,
        allowed=True,
        available=True,
        component=True,
        skill=True,
        wip=wip,
        wip_limit=1,
        assigned_points=points,
        capacity=5,
    )


def ticket(key, **fields):
    values = {"key": key, "status": "To Do", "assignee_id": None, "story_points": 3}
    return MockJira().search(scope="active").issues[0].model_copy(update=values | fields)


def test_priority_and_shared_capacity():
    issues = [ticket("A", priority="Low"), ticket("B", priority="High")]
    team = [member("dev")]
    plan = plan_sprint(issues, team, lambda _: team)
    assert plan == plan_sprint(issues[::-1], team, lambda _: team)
    assert [move.issue_key for move in plan.moves] == ["B"]
    assert plan.manual_review == ["A"]
    assert plan.projected["dev"].points == 3
    assert team[0].assigned_points == 0


def test_shared_wip_and_remaining_overload():
    team = [member("a", 3, 3), member("b")]
    issues = [ticket(key, status="In Progress", assignee_id="a", story_points=1) for key in "ABC"]
    plan = plan_sprint(issues, team, lambda _: team)
    assert len(plan.moves) == 1
    assert plan.projected["b"].wip == 1
    assert plan.projected["a"].wip == 2
    assert plan.remaining_overload == ["a"]


def test_stop_after_capacity_relief():
    team = [member("a", 6), member("b")]
    issues = [ticket(key, assignee_id="a") for key in "AB"]
    plan = plan_sprint(issues, team, lambda _: team)
    assert len(plan.moves) == 1
    assert plan.moves[0].reason == "over_capacity"
    assert sum(load.points for load in plan.projected.values()) == 6


def test_protected_and_unknown_work():
    team = [member("a")]
    issues = [
        ticket(status, status=status) for status in ("Blocked", "Done", "In Review", "Testing")
    ]
    issues.extend([ticket("A", blocked_by="B"), ticket("B", story_points=None)])
    plan = plan_sprint(issues, team, lambda _: team)
    assert not plan.moves
    assert plan.manual_review == ["B"]
    with pytest.raises(ValueError, match="Duplicate"):
        plan_sprint(issues * 2, team, lambda _: team)


def test_balance_preview():
    with TestClient(app) as client:
        plan = client.get("/demo/balance").json()
        assert client.get("/demo/balance").json() == plan
        assert plan["before"]["demo-01"]["wip"] == 6
        assert plan["projected"]["demo-01"]["wip"] == 4
        assert all(move["decision"] == "pending_approval" for move in plan["moves"])
        for load in plan["projected"].values():
            assert load["points"] <= load["capacity"]
            assert load["wip"] <= load["wip_limit"]
