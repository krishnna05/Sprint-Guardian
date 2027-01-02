from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app import operations, workflows
from app.main import app
from app.reviewer import OPERATIONS, SCOPE

RUN = f"/demo/runs/{uuid4()}"
WRITES = ["/demo/runs", "/demo/runs/queue", RUN + "/resume"]
MONITOR = ["/metrics", "/operations/summary"]
HEADERS = {"Authorization": "Bearer test-token"}


@pytest.fixture
def access(monkeypatch):
    db = MagicMock()
    db.execute = AsyncMock()
    pool = MagicMock()
    pool.connection.return_value.__aenter__.return_value = db
    monkeypatch.setattr(app.state, "pool", pool, raising=False)
    cursor = db.execute.return_value
    return TestClient(app, client=(str(uuid4()), 50000)), cursor.fetchone


@pytest.mark.parametrize("path", WRITES + [RUN] + MONITOR)
def test_missing_invalid_and_cross_scope(access, path):
    client, lookup = access
    method = client.post if path in WRITES else client.get
    assert method(path).status_code == 401
    lookup.assert_not_awaited()
    lookup.return_value = None
    assert method(path, headers=HEADERS).status_code == 401
    lookup.return_value = ("user", "jira:other", "viewer")
    assert method(path, headers=HEADERS).status_code == 403
    lookup.return_value = ("user", SCOPE if path in MONITOR else OPERATIONS, "viewer")
    assert method(path, headers=HEADERS).status_code == 403


@pytest.mark.parametrize("path", WRITES)
def test_only_approvers_can_start_or_resume(access, monkeypatch, path):
    client, lookup = access
    create = AsyncMock()
    resume = AsyncMock(return_value=None)
    monkeypatch.setattr(workflows, "create_run", create)
    monkeypatch.setattr(workflows, "resume", resume)
    monkeypatch.setattr(workflows, "get_run", AsyncMock(return_value=None))
    lookup.return_value = ("user", SCOPE, "viewer")
    assert client.post(path, headers=HEADERS).status_code == 403
    create.assert_not_awaited()
    resume.assert_not_awaited()
    lookup.return_value = ("lead", SCOPE, "approver")
    # A missing mocked run proves the request reached the workflow.
    assert client.post(path, headers=HEADERS).status_code == 404
    assert create.await_count == int(path != RUN + "/resume")
    assert resume.await_count == int(path != "/demo/runs/queue")


def test_viewer_can_check_status(access, monkeypatch):
    client, lookup = access
    lookup.return_value = ("user", SCOPE, "viewer")
    read = AsyncMock(return_value=None)
    monkeypatch.setattr(workflows, "get_run", read)
    assert client.get(RUN, headers=HEADERS).status_code == 404
    read.assert_awaited_once()


def test_monitoring_scope(access, monkeypatch):
    client, lookup = access
    lookup.return_value = ("service", OPERATIONS, "viewer")
    monkeypatch.setattr(
        operations,
        "snapshot",
        AsyncMock(
            return_value={
                "worker_up": True,
                "due": 0,
                "delayed": 0,
                "oldest_seconds": 0,
                "failed_runs": 0,
                "steps": [],
            }
        ),
    )
    for path in MONITOR:
        assert client.get(path, headers=HEADERS).status_code == 200
