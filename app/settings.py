"""Read only the settings required by the running service."""

import os
import re
from dataclasses import dataclass, field
from uuid import UUID

from psycopg import ProgrammingError
from psycopg.conninfo import conninfo_to_dict


def required(key: str) -> str:
    value = os.getenv(key, "")
    if not value.strip():
        raise ValueError(f"Missing {key}")
    return value


def database_url() -> str:
    value = required("DATABASE_URL")
    try:
        conninfo_to_dict(value)
    except ProgrammingError:
        raise ValueError("Invalid DATABASE_URL") from None
    return value


def allowed_hosts() -> list[str]:
    hosts = ["localhost", "127.0.0.1"]
    for item in os.getenv("EXTRA_ALLOWED_HOSTS", "").split(","):
        host = item.strip().lower()
        if not host:
            continue
        if len(host) > 253 or not all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part) for part in host.split(".")
        ):
            raise ValueError("Invalid EXTRA_ALLOWED_HOSTS")
        hosts.append(host)
    return hosts


def bounded(key: str, default: int, maximum: int) -> int:
    try:
        value = int(os.getenv(key, str(default)))
    except ValueError:
        raise ValueError(f"Invalid {key}") from None
    if not 1 <= value <= maximum:
        raise ValueError(f"{key} must be between 1 and {maximum}")
    return value


@dataclass(frozen=True)
class JiraSettings:
    cloud: UUID
    project: str
    email: str = field(repr=False)
    token: str = field(repr=False)
    points_field: str

    @classmethod
    def load(cls) -> "JiraSettings":
        project = required("JIRA_PROJECT_KEY")
        points = os.getenv("JIRA_POINTS_FIELD", "")
        if not re.fullmatch("[A-Z][A-Z0-9_]*", project):
            raise ValueError("Invalid JIRA_PROJECT_KEY")
        if points and not re.fullmatch("customfield_[0-9]+", points):
            raise ValueError("Invalid JIRA_POINTS_FIELD")
        return cls(
            UUID(required("JIRA_CLOUD_ID")),
            project,
            required("JIRA_EMAIL"),
            required("JIRA_API_TOKEN"),
            points,
        )
