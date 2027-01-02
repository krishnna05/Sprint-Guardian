import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from psycopg_pool import PoolTimeout, TooManyRequests

from app.guardrails import BODY_LIMIT, Guardrails, RateLimiter
from app.main import app
from app.telemetry import RequestMetrics, logger


def isolated_client():
    api = FastAPI()
    api.add_middleware(Guardrails, limiter=RateLimiter({"read": 1, "write": 1, "protected": 1}))
    api.add_middleware(RequestMetrics)

    @api.post("/echo")
    async def echo(request: Request):
        return len(await request.body())

    @api.get("/error")
    async def fail():
        raise RuntimeError("private payload")

    @api.get("/health/live")
    async def live():
        return "ok"

    return TestClient(api)


def test_sliding_window_and_bounded_storage():
    now = 0
    limiter = RateLimiter({"read": 2}, max_keys=2, clock=lambda: now)
    assert limiter.retry_after("a", "read") == 0
    now = 15
    assert limiter.retry_after("b", "read") == 0
    assert limiter.retry_after("a", "read") == 0
    assert limiter.retry_after("a", "read") == 45
    assert limiter.retry_after("c", "read") == 60
    now = 60
    assert limiter.retry_after("a", "read") == 0
    assert limiter.retry_after("a", "read") == 15
    now = 75
    assert limiter.retry_after("c", "read") == 0
    assert len(limiter.windows) == 2


def test_rate_limit_isolation_and_probe_availability():
    client = isolated_client()
    assert client.get("/unknown").status_code == 404
    limited = client.get("/another", headers={"X-Forwarded-For": "192.0.2.1"})
    assert limited.status_code == 429
    assert 1 <= int(limited.headers["retry-after"]) <= 60
    assert limited.headers["x-request-id"]
    assert client.get("/health/live").status_code == 200
    assert client.post("/echo", content=b"hello").json() == 5
    assert client.post("/echo").status_code == 429
    assert client.get("/jira/project").status_code == 404
    assert client.get("/demo/runs/123/reviews").status_code == 429


def test_size_boundary_and_oversized_requests():
    assert isolated_client().post("/echo", content=b"x" * BODY_LIMIT).json() == BODY_LIMIT
    assert isolated_client().post("/echo", content=b"x" * (BODY_LIMIT + 1)).status_code == 413
    assert isolated_client().post("/echo", headers={"Content-Length": "bad"}).status_code == 400


def test_streaming_and_body_deadline():
    async def check(receive, status):
        handler, send = AsyncMock(), AsyncMock()
        scope = {"type": "http", "path": "/echo", "method": "POST", "headers": []}
        await Guardrails(handler, body_timeout=0.1)(scope, receive, send)
        handler.assert_not_called()
        assert send.await_args_list[0].args[0]["status"] == status

    chunks = AsyncMock(
        side_effect=[
            {"type": "http.request", "body": b"a" * BODY_LIMIT, "more_body": True},
            {"type": "http.request", "body": b"b"},
        ]
    )
    asyncio.run(check(chunks, 413))
    asyncio.run(check(lambda: asyncio.sleep(1), 408))


def test_host_origin_and_response_headers():
    client = TestClient(app)
    assert client.get("/", headers={"Host": "other.invalid"}).status_code == 400
    assert client.post("/demo/runs", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    for path in ("/", "/assets/operations.html"):
        headers = client.get(path).headers
        assert headers["X-Frame-Options"] == "DENY"
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert client.get("/demo/issues").headers["Cache-Control"] == "no-store"


def test_failures_do_not_echo_inputs_or_exception_details():
    with patch.object(logger, "log") as log:
        response = isolated_client().get("/error")
    assert response.status_code == 500
    assert response.headers["x-request-id"]
    assert "private payload" not in response.text + str(log.call_args_list)
    invalid = TestClient(app).get("/demo/issues?limit=private-value")
    assert invalid.status_code == 422
    assert "private-value" not in invalid.text


@pytest.mark.parametrize("exception", [PoolTimeout, TooManyRequests])
def test_database_backpressure(monkeypatch, exception):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/test")
    with TestClient(app) as client:
        connection = AsyncMock()
        connection.__aenter__.side_effect = exception("private connection details")
        monkeypatch.setattr(app.state.pool, "connection", lambda: connection)
        response = client.get(
            "/demo/runs/00000000-0000-4000-8000-000000000001",
            headers={"Authorization": "Bearer test"},
        )
        assert response.status_code == 503
        assert response.headers["Retry-After"] == "3"
        assert "private" not in response.text
