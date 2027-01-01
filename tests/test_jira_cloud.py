from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest

from app.integrations.jira_cloud import pages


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
    assert batches[1][0].points == 5
    assert batches[1][0].owner is None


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
