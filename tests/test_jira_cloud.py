from datetime import date
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest

from app.core.allocation import plan_sprint
from app.core.health import inspect_sprint
from app.integrations.jira import Issue
from app.integrations.jira_cloud import normalize, pages
from app.integrations.mock_jira import MockJira


def test_read_only_pagination():
    cloud = uuid4()
    requests = []

    def handler(request):
        requests.append(request)
        assert request.method == "GET"
        assert request.url.path == f"/ex/jira/{cloud}/rest/api/3/search/jql"
        assert 'updated >= "-8m"' in request.url.params["jql"]
        if len(requests) == 1:
            return httpx.Response(200, json={"issues": [], "nextPageToken": "second"})
        assert request.url.params["nextPageToken"] == "second"
        fields = {
            "summary": "Demo",
            "project": {"key": "ENG"},
            "status": {"name": "Open"},
            "updated": "2026-06-01T10:00:00.000+0000",
            "customfield_42": 5,
        }
        return httpx.Response(200, json={"issues": [{"key": "ENG-1", "fields": fields}]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        batches = list(pages(client, cloud, "ENG", 8, "customfield_42"))
    assert batches[1][0].story_points == 5
    assert batches[1][0].assignee_id is None


@pytest.mark.parametrize(("status", "attempts"), [(429, 4), (503, 4), (401, 1), (403, 1)])
def test_bounded_retries(status, attempts):
    def handler(request):
        return httpx.Response(status, headers={"Retry-After": "6"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with patch("app.integrations.jira_cloud.time.sleep") as sleep:
            with pytest.raises(httpx.HTTPStatusError):
                list(pages(client, uuid4(), "ENG", None))
            assert sleep.call_count == attempts - 1
            assert all(call.args[0] >= 6 for call in sleep.call_args_list)


def test_repeated_token():
    def handler(request):
        return httpx.Response(200, json={"issues": [], "nextPageToken": "same"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValueError, match="token"):
            list(pages(client, uuid4(), "ENG", None))


def cloud_issue(**fields):
    return normalize(
        {
            "key": "ENG-42",
            "fields": {
                "project": {"key": "ENG"},
                "summary": "Test",
                "status": {"name": "Open"},
                "updated": "2026-06-02T12:00:00+05:30",
                **fields,
            },
        },
        "ENG",
        "customfield_42",
    )


def test_shared_contract_and_source_metadata():
    issue = cloud_issue(
        customfield_42=2.5,
        assignee={"accountId": "member"},
        priority={"name": "High", "id": "priority-id"},
        labels=["backend"],
        components=[{"name": "API", "id": "source-id"}, {"name": "Search"}],
        duedate="2026-06-03",
    )
    assert type(issue) is type(MockJira().search(limit=1).issues[0]) is Issue
    assert issue.story_points == 2.5 and issue.assignee_id == "member"
    assert issue.priority == "High" and issue.due_date == date(2026, 6, 3)
    assert issue.component == "API" and issue.components == ("API", "Search")
    assert issue.labels == ("backend",)
    assert issue.source_fields["components"][0]["id"] == "source-id"
    assert "source-id" not in issue.model_dump_json()
    assert "source_fields" not in issue.model_dump()


def test_unknown_sprint_is_not_backlog_or_active():
    issue = cloud_issue(components=None, priority=None, labels=None)
    assert issue.scope is issue.sprint_id is issue.component is issue.story_points is None
    with pytest.raises(ValueError, match="active sprint"):
        inspect_sprint([issue], as_of=issue.updated_at, sprint_end=date(2026, 6, 4))
    with pytest.raises(ValueError, match="active sprint"):
        plan_sprint([issue], [], lambda _: [])


@pytest.mark.parametrize("value", [-1, True, float("inf"), float("nan"), "invalid"])
def test_reject_invalid_estimates(value):
    with pytest.raises(ValueError, match="story_points"):
        cloud_issue(customfield_42=value)


def test_invalid_project_or_naive_timestamp():
    with pytest.raises(ValueError, match="project"):
        cloud_issue(project={"key": "OTHER"})
    with pytest.raises(ValueError, match="updated_at"):
        cloud_issue(updated="2026-06-02T12:00:00")


def test_legacy_saved_issue_roundtrip():
    issue = MockJira().search(scope="active", limit=1).issues[0]
    old = issue.model_dump(mode="json", exclude={"components", "labels"})
    assert Issue.model_validate(old) == issue
    assert Issue.model_validate_json(issue.model_dump_json()) == issue
