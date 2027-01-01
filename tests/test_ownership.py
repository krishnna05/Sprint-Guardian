import pytest
from fastapi.testclient import TestClient

from app.core.ownership import Candidate, recommend
from app.demo import app
from app.integrations.mock_jira import MockJira, demo_candidates


def member(account="a", **changes):
    values = {
        "account_id": account,
        "allowed": True,
        "available": True,
        "wip": 1,
        "wip_limit": 2,
        "assigned_points": 7,
        "capacity": 10,
        "component": True,
        "skill": True,
    }
    return Candidate(**(values | changes))


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"allowed": False}, "not_allowed"),
        ({"available": False}, "unavailable"),
        ({"wip": 2}, "wip_limit"),
        ({"assigned_points": 8}, "over_capacity"),
        ({"assigned_points": None}, "unknown_estimate"),
    ],
)
def test_blockers_override_scores(change, reason):
    strong = member(label=True, recent_work=True, activity=True, backup=True, **change)
    result = recommend([strong, member("b", skill=False)], points=3)
    assert result.proposed_owner == "b"
    assert result.candidates[1].blockers == [reason]
    assert recommend([strong], points=3).proposed_owner is None


def test_scores_and_approval():
    result = recommend([member()], points=3)
    assert (result.confidence, result.decision) == ("high", "pending_approval")
    assert result.candidates[0].score == 7
    assert recommend([member()], points=3, current_owner="a").decision == "keep_owner"
    risky = recommend([member(activity=True)], points=3, blocked=True)
    assert risky.confidence == "medium"
    assert risky.candidates[0].evidence["cannot_unblock"] == -2


def test_ambiguous_or_missing_evidence():
    pair = [member("b"), member()]
    result = recommend(pair, points=1)
    assert result == recommend(pair[::-1], points=1)
    assert result.decision == "manual_review"
    assert recommend([member()], points=None).proposed_owner is None
    assert (
        recommend(
            [member(component=False, recent_work=True, activity=True)], points=1
        ).proposed_owner
        is None
    )


def test_current_issue_excluded_from_load():
    issue = MockJira().search(scope="active").issues[0]
    owner = demo_candidates(issue, [issue], [])[0]
    assert owner.account_id == issue.assignee_id
    assert owner.assigned_points == owner.wip == 0


def test_demo_recommendation():
    with TestClient(app) as client:
        result = client.get("/demo/issues/ENG-362/owner").json()
        assert len(result["candidates"]) == 10
        assert result["decision"] == "pending_approval"
        assert client.get("/demo/issues/ENG-376/owner").status_code == 409
        assert client.get("/demo/issues/ENG-1/owner").status_code == 404
