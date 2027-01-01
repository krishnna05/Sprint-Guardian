from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from benchmarks.sprints import measure
from evaluations import codex_eval, policy


def test_ownership_boundaries():
    report = policy.evaluate_ownership()
    assert report["cases"] == report["matches"] == 512
    assert report["violations"] == 0
    assert 0 < report["abstentions"] < report["cases"]


def test_risk_boundaries():
    report = policy.evaluate_risks()
    assert report["exact"] == report["cases"] == 288
    assert report["true_positives"] > 0
    assert report["precision"] == report["recall"] == 1


def test_failures_count_as_misses(monkeypatch):
    model = Mock(
        side_effect=[
            SimpleNamespace(risk="blocked"),
            ValueError(),
            codex_eval.AnalysisUnavailable(),
            SimpleNamespace(risk="stale"),
        ]
    )
    monkeypatch.setattr(codex_eval, "generate_advice", model)
    result = codex_eval.evaluate(
        {"ENG-356": "blocked", "ENG-367": "overdue", "ENG-381": "reopened", "ENG-389": "sprint_end"}
    )
    assert result["cases"] == 4
    assert result["accepted"] == 2
    assert result["matches"] == 1
    assert result["first_rule_matches"] == 3
    assert result["results"][1]["error"] == "invalid_response"
    assert result["results"][2]["error"] == "unavailable"


def test_check_all_labels_before_spending_model_calls(monkeypatch):
    model = Mock()
    monkeypatch.setattr(codex_eval, "generate_advice", model)
    with pytest.raises(ValueError, match="ENG-366"):
        codex_eval.evaluate({**codex_eval.LABELS, "ENG-366": "overdue"})
    model.assert_not_called()


def test_nearest_rank_and_warmup(monkeypatch):
    ticks = iter(t for i in range(1, 21) for t in (0, i * 1_000_000))
    monkeypatch.setattr("benchmarks.sprints.perf_counter_ns", lambda: next(ticks))
    operation = Mock()
    report = measure(operation, 20)
    assert operation.call_count == 25
    assert report["p50_ms"] == 10.5
    assert report["p95_ms"] == 19
