"""Normalized read contract shared by Jira sources."""

from datetime import date, datetime
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

Scope = Literal["active", "closed", "backlog"]


class Issue(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str
    summary: str
    component: str
    priority: str
    status: str
    assignee_id: str | None
    story_points: int | None
    updated_at: datetime
    scope: Scope
    sprint_id: int | None
    blocked_by: str | None
    due_date: date | None = None
    reopened: bool = False


class IssuePage(BaseModel):
    total: int
    next_offset: int | None
    issues: list[Issue]


class JiraReader(Protocol):
    def search(
        self, *, scope: Scope | None = None, offset: int = 0, limit: int = 50
    ) -> IssuePage: ...
