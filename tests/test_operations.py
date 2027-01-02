import json
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families
from psycopg import OperationalError

from app.main import app
from app.operations import export
from app.telemetry import logger


def test_safe_route_labels_and_correlation():
    client = TestClient(app)
    with patch.object(logger, "log") as log:
        response = client.get(
            "/demo/issues/private-key/analysis?search=private-query",
            headers={"Authorization": "Bearer private-token"},
        )
    assert response.status_code == 404
    raw = log.call_args.args[1]
    record = json.loads(raw)
    assert record["request_id"] == response.headers["x-request-id"]
    assert record["route"] == "/demo/issues/{issue_key}/analysis"
    assert record["duration_ms"] >= 0
    assert "private-" not in raw


def test_prometheus_export():
    data = {
        "worker_up": False,
        "due": 3,
        "delayed": 1,
        "oldest_seconds": 12,
        "failed_runs": 0,
        "steps": [{"step": "health", "successes": 5, "retries": 2, "failures": 0, "p95_ms": 15}],
    }
    text = export(data).decode()
    assert "private-" not in text
    samples = [s for metric in text_string_to_metric_families(text) for s in metric.samples]
    assert any(s.name == "guardian_step_p95_seconds" and s.value == 0.015 for s in samples)
    assert any(s.name == "guardian_worker_up" and s.value == 0 for s in samples)


def test_unavailable_database(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/test")
    with TestClient(app) as client:
        context = AsyncMock()
        context.__aenter__.side_effect = OperationalError("secret-text")
        monkeypatch.setattr(app.state.pool, "connection", lambda: context)
        for path in ("/metrics", "/operations/summary"):
            response = client.get(path, headers={"Authorization": "Bearer test"})
            assert response.status_code == 503
            assert "secret-text" not in response.text
