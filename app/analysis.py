"""Generate a demo analysis locally with python -m app.analysis ENG-356."""

import argparse
import hashlib
import json
import re
from dataclasses import asdict
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.health import inspect_sprint
from app.core.ownership import recommend
from app.integrations.codex import AnalysisUnavailable, generate
from app.integrations.mock_jira import AS_OF, SPRINT_END, MockJira, demo_candidates

CACHE = Path(__file__).resolve().parents[1] / ".analysis"


class Advice(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    risk: str
    impact: str = Field(min_length=1, max_length=300)
    next_action: str = Field(min_length=1, max_length=300)
    question: str = Field(min_length=1, max_length=300)


class Analysis(BaseModel):
    issue_key: str
    source: Literal["codex", "rules"]
    advice: Advice
    proposed_owner: str | None
    decision: str
    confidence: str


def context_for(key: str) -> dict:
    reader = MockJira()
    sprint = reader.search(scope="active", limit=100).issues
    health = inspect_sprint(sprint, as_of=AS_OF, sprint_end=SPRINT_END)
    finding = next((item for item in health.findings if item.issue_key == key), None)
    if not finding:
        raise KeyError("Expected a flagged active demo issue")
    issue = next(i for i in sprint if i.key == key)
    history = []
    offset: int | None = 0
    while offset is not None:
        page = reader.search(scope="closed", offset=offset, limit=100)
        history.extend(page.issues)
        offset = page.next_offset
    owner = recommend(
        demo_candidates(issue, sprint, history),
        points=issue.story_points,
        current_owner=issue.assignee_id,
        blocked=bool(issue.blocked_by),
    )
    return {
        "issue": issue.model_dump(mode="json", exclude={"components", "labels"}),
        "as_of": AS_OF.isoformat(),
        "risks": [asdict(risk) for risk in finding.risks],
        "proposed_owner": owner.proposed_owner,
        "decision": owner.decision,
        "confidence": owner.confidence,
    }


def validate(raw: str, codes: list[str]) -> Advice:
    advice = Advice.model_validate_json(raw)
    if advice.risk not in codes or re.search(
        r"\b[A-Z]+-\d+\b", advice.model_dump_json(), re.IGNORECASE
    ):
        raise ValueError("Unsupported risk or identifier")
    return advice


def generate_advice(context: dict) -> Advice:
    codes = [risk["code"] for risk in context["risks"]]
    schema = Advice.model_json_schema()
    schema["properties"]["risk"]["enum"] = codes
    return validate(generate(context, schema), codes)


def analyze(key: str, *, refresh: bool = False) -> Analysis:
    context = context_for(key)
    codes = [risk["code"] for risk in context["risks"]]
    fingerprint = hashlib.sha256(json.dumps(context, sort_keys=True).encode()).hexdigest()
    path = CACHE / f"{fingerprint}.json"
    if refresh:
        advice = generate_advice(context)
        CACHE.mkdir(exist_ok=True)
        with NamedTemporaryFile("w", dir=CACHE, delete=False, encoding="utf-8") as tmp:
            tmp.write(advice.model_dump_json())
        Path(tmp.name).replace(path)
    else:
        try:
            advice = validate(path.read_text(encoding="utf-8"), codes)
        except (OSError, ValueError):
            risk = context["risks"][0]
            return Analysis(
                issue_key=key,
                source="rules",
                advice=Advice(
                    risk=risk["code"],
                    impact=risk["evidence"],
                    next_action=risk["next_action"],
                    question="What needs to happen before this issue can move forward?",
                ),
                **context,
            )
    return Analysis(issue_key=key, source="codex", advice=advice, **context)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("issue_key")
    args = parser.parse_args()
    try:
        print(analyze(args.issue_key, refresh=True).model_dump_json(indent=2))
    except (KeyError, AnalysisUnavailable) as exc:
        parser.error(str(exc))
    except ValueError:
        parser.error("Codex response rejected by the ticket schema or evidence checks")
