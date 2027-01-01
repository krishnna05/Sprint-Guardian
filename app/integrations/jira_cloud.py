"""Read-only enhanced JQL search for Jira Cloud."""

import random
import re
import time
from collections.abc import Iterator
from uuid import UUID

import httpx
from pydantic import AwareDatetime, BaseModel, Field


class Ticket(BaseModel):
    key: str
    summary: str
    status: str
    owner: str | None
    updated: AwareDatetime
    points: float | None = Field(ge=0, allow_inf_nan=False)
    metadata: dict


def fetch(client: httpx.Client, url: str, params: dict) -> dict:
    attempt = 0
    while True:
        try:
            response = client.get(url, params=params)
        except httpx.TransportError:
            if attempt == 3:
                raise
            minimum = 0
        else:
            if response.status_code not in {429, 500, 502, 503, 504} or attempt == 3:
                response.raise_for_status()
                return response.json()
            minimum = int(response.headers.get("Retry-After", "0"))
            if minimum > 60:
                response.raise_for_status()
        time.sleep(max(minimum, 2**attempt) + random.random())
        attempt += 1


def pages(
    client: httpx.Client, cloud: UUID, project: str, minutes: int | None, points_field: str = ""
) -> Iterator[list[Ticket]]:
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", project):
        raise ValueError("Invalid Jira project key")
    fields = [
        "summary",
        "status",
        "assignee",
        "updated",
        "priority",
        "components",
        "labels",
        "duedate",
        "project",
    ]
    if points_field:
        if not re.fullmatch(r"customfield_[0-9]+", points_field):
            raise ValueError("Invalid points field")
        fields.append(points_field)
    jql = f'project = "{project}"'
    if minutes is not None:
        jql += f' AND updated >= "-{minutes}m"'
    params = {
        "jql": jql + " ORDER BY updated ASC, key ASC",
        "fields": ",".join(fields),
        "maxResults": 100,
    }
    url = f"https://api.atlassian.com/ex/jira/{cloud}/rest/api/3/search/jql"
    seen = set()
    while True:
        data = fetch(client, url, params)
        batch = []
        for item in data["issues"]:
            raw = item["fields"]
            if raw["project"]["key"] != project or not item["key"].startswith(project + "-"):
                raise ValueError("Unexpected project in response")
            batch.append(
                Ticket(
                    key=item["key"],
                    summary=raw["summary"],
                    status=raw["status"]["name"],
                    owner=(raw.get("assignee") or {}).get("accountId"),
                    updated=raw["updated"],
                    points=raw.get(points_field) if points_field else None,
                    metadata={
                        k: raw.get(k) for k in ("priority", "components", "labels", "duedate")
                    },
                )
            )
        yield batch
        token = data.get("nextPageToken")
        if not token and data.get("isLast", True) is True:
            return
        if not token or token in seen:
            raise ValueError("Missing or repeated Jira page token")
        seen.add(token)
        params["nextPageToken"] = token
