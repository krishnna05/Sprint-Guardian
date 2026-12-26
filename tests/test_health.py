from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from psycopg import OperationalError

from app.main import app


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/test")
    with TestClient(app) as client:
        yield client


def test_live(client):
    assert client.get("/health/live").json() == {"status": "ok"}


def test_ready(client, monkeypatch):
    connection = AsyncMock()
    context = AsyncMock()
    context.__aenter__.return_value = connection
    monkeypatch.setattr(app.state.pool, "connection", lambda: context)
    assert client.get("/health/ready").json() == {"status": "ready"}
    connection.execute.assert_awaited_once_with("SELECT 1")


def test_unavailable(client, monkeypatch):
    context = AsyncMock()
    context.__aenter__.side_effect = OperationalError("private connection details")
    monkeypatch.setattr(app.state.pool, "connection", lambda: context)
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}
