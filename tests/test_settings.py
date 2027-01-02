from uuid import uuid4

import pytest
import yaml

from app.provision import SERVICES, passwords
from app.settings import JiraSettings, allowed_hosts, bounded, database_url


def test_distinct_passwords(monkeypatch):
    for service in SERVICES:
        monkeypatch.setenv(service.upper() + "_DB_PASSWORD", service)
    monkeypatch.setenv("PGPASSWORD", "api")
    with pytest.raises(ValueError, match="distinct"):
        passwords()
    monkeypatch.setenv("PGPASSWORD", "root")
    assert set(passwords()) == set(SERVICES)


@pytest.mark.parametrize("value", ["0", "101", "private-value"])
def test_pool_bounds(monkeypatch, value):
    monkeypatch.setenv("DB_POOL_SIZE", value)
    with pytest.raises(ValueError, match="DB_POOL_SIZE"):
        bounded("DB_POOL_SIZE", 5, 100)


def test_settings_hide_secrets(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "invalid private-value")
    with pytest.raises(ValueError, match="^Invalid DATABASE_URL$"):
        database_url()
    for key, value in {
        "CLOUD_ID": str(uuid4()),
        "PROJECT_KEY": "ENG",
        "API_TOKEN": "private-value",
        "EMAIL": "private-email",
        "POINTS_FIELD": "",
    }.items():
        monkeypatch.setenv("JIRA_" + key, value)
    assert "private" not in repr(JiraSettings.load())


def test_hosts(monkeypatch):
    monkeypatch.setenv("EXTRA_ALLOWED_HOSTS", "EXAMPLE.org, app.example.org")
    assert allowed_hosts() == ["localhost", "127.0.0.1", "example.org", "app.example.org"]
    monkeypatch.setenv("EXTRA_ALLOWED_HOSTS", "*")
    with pytest.raises(ValueError):
        allowed_hosts()


def test_compose_separates_credentials():
    with open("compose.yaml", encoding="utf8") as source:
        services = yaml.safe_load(source)["services"]
    for name in SERVICES:
        env = services[name]["environment"]
        assert env["DATABASE_URL"].startswith(f"postgresql://guardian_{name}@")
        assert name.upper() + "_DB_PASSWORD" in env["PGPASSWORD"]
        assert "POSTGRES_PASSWORD" not in str(env)
        assert not any(key.endswith("_DB_PASSWORD") for key in env)
