"""Normalized read contract shared by Jira sources."""

from datetime import date
from typing import Literal, Protocol

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    computed_field,
    model_validator,
)

Scope = Literal["active", "closed", "backlog"]


class Issue(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str
    summary: str
    components: tuple[str, ...] = ()
    labels: tuple[str, ...] = ()
    priority: str | None = None
    status: str
    assignee_id: str | None
    story_points: StrictInt | StrictFloat | None = Field(ge=0, allow_inf_nan=False)
    updated_at: AwareDatetime
    # Project search alone cannot establish sprint membership.
    scope: Scope | None = None
    sprint_id: int | None = None
    blocked_by: str | None = None
    due_date: date | None = None
    reopened: bool = False
    # Preserve Jira IDs and other source details only for the database adapter.
    source_fields: dict = Field(default_factory=dict, exclude=True, repr=False)

    @model_validator(mode="before")
    @classmethod
    def read_legacy_snapshot(cls, data: object) -> object:
        if isinstance(data, dict) and "components" not in data and data.get("component"):
            return {**data, "components": (data["component"],)}
        return data

    @computed_field  # type: ignore[prop-decorator]
    @property
    def component(self) -> str | None:
        """Keep the first component available to existing dashboard clients."""
        return self.components[0] if self.components else None


class IssuePage(BaseModel):
    total: int
    next_offset: int | None
    issues: list[Issue]


class JiraReader(Protocol):
    def search(
        self, *, scope: Scope | None = None, offset: int = 0, limit: int = 50
    ) -> IssuePage: ...
