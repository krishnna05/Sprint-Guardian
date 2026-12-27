"""Standalone offline API: python -m uvicorn app.demo:app"""

from datetime import datetime
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Query

from app.integrations.jira import IssuePage, JiraReader, Scope
from app.integrations.mock_jira import AS_OF, MockJira

router = APIRouter(prefix="/demo", tags=["Synthetic Jira"])


@lru_cache(maxsize=1)
def demo_reader() -> JiraReader:
    return MockJira()


class DemoPage(IssuePage):
    synthetic: bool = True
    as_of: datetime = AS_OF


@router.get("/issues")
def list_issues(
    reader: Annotated[JiraReader, Depends(demo_reader)],
    scope: Scope | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> DemoPage:
    page = reader.search(scope=scope, offset=offset, limit=limit)
    return DemoPage(**page.model_dump())


app = FastAPI(title="Sprint Guardian Offline Demo")
app.include_router(router)
