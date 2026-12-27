import pytest
from fastapi.testclient import TestClient

from app.demo import app
from app.integrations.mock_jira import MockJira


def test_offline_pagination(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with TestClient(app) as client:
        offset = 0
        keys = []
        while offset is not None:
            page = client.get("/demo/issues", params={"offset": offset, "limit": 73}).json()
            assert page["synthetic"] and page["total"] == 500
            keys.extend(issue["key"] for issue in page["issues"])
            assert page["next_offset"] in (None, offset + 73)
            offset = page["next_offset"]
        assert keys == [f"ENG-{i}" for i in range(1, 501)]


def test_snapshot():
    reader = MockJira()
    page = reader.search(scope="active")
    assert page == MockJira().search(scope="active")
    assert page.total == 50
    assert reader.search(scope="closed").total == 350
    assert reader.search(scope="backlog").total == 100
    assert reader.search(offset=500).issues == []
    active = {issue.key: issue for issue in page.issues}
    blocked = [issue for issue in page.issues if issue.status == "Blocked"]
    assert len(blocked) == 5
    assert all(active[issue.blocked_by].status == "In Progress" for issue in blocked)
    assert sum(issue.assignee_id is None for issue in page.issues) == 5


@pytest.mark.parametrize("query", ["offset=-1", "limit=0", "limit=101", "scope=unknown"])
def test_invalid_filters(query):
    with TestClient(app) as client:
        assert client.get(f"/demo/issues?{query}").status_code == 422
