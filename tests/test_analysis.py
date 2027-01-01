import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app import analysis
from app.demo import app
from app.integrations import codex

ADVICE = {
    "risk": "blocked",
    "impact": "The dependency is blocking implementation.",
    "next_action": "Confirm a resolution date.",
    "question": "Who owns the dependency?",
}


@pytest.fixture
def generator(monkeypatch):
    mock = Mock(return_value=json.dumps(ADVICE))
    monkeypatch.setattr(analysis, "generate", mock)
    with TemporaryDirectory() as folder:
        monkeypatch.setattr(analysis, "CACHE", Path(folder))
        yield mock


def test_reads_never_launch_codex(generator):
    with TestClient(app) as client:
        path = "/demo/issues/ENG-356/analysis"
        fallback = client.get(path).json()
        assert fallback["source"] == "rules"
        assert client.get("/demo/issues/SG-1/analysis").status_code == 404
        generator.assert_not_called()
        result = analysis.analyze("ENG-356", refresh=True)
        assert result.source == "codex"
        assert result.decision == fallback["decision"] == "manual_review"
        assert client.get(path).json() == result.model_dump()
        generator.assert_called_once()
        context, schema = generator.call_args.args
        assert schema["properties"]["risk"]["enum"] == [r["code"] for r in context["risks"]]


@pytest.mark.parametrize(
    "bad",
    [
        "not JSON",
        json.dumps(ADVICE | {"decision": "approved"}),
        json.dumps(ADVICE | {"risk": "unassigned"}),
        json.dumps(ADVICE | {"next_action": "Assign demo-01"}),
        json.dumps(ADVICE | {"question": " "}),
    ],
)
def test_rejected_refresh_preserves_previous_result(generator, bad):
    saved = analysis.analyze("ENG-356", refresh=True)
    generator.return_value = bad
    with pytest.raises(ValueError):
        analysis.analyze("ENG-356", refresh=True)
    assert analysis.analyze("ENG-356") == saved


def test_corrupt_cache_falls_back(generator):
    analysis.analyze("ENG-356", refresh=True)
    next(analysis.CACHE.glob("*.json")).write_text("{}")
    assert analysis.analyze("ENG-356").source == "rules"


def test_cli_isolation_and_timeout(monkeypatch):
    monkeypatch.setenv("JIRA_API_TOKEN", "fixture-only")
    monkeypatch.setattr(codex.shutil, "which", lambda _: "codex")
    process = Mock(side_effect=subprocess.TimeoutExpired("codex", 90))
    monkeypatch.setattr(codex.subprocess, "run", process)
    with pytest.raises(codex.AnalysisUnavailable, match="timed out"):
        codex.generate({"summary": "demo"}, {})
    command = process.call_args.args[0]
    options = process.call_args.kwargs
    assert command[command.index("--sandbox") + 1] == "read-only"
    assert "JIRA_API_TOKEN" not in options["env"]
    assert not options["cwd"].exists()
