"""Opt-in live evaluation. Run python -m evaluations.codex_eval > codex.json."""

import json
from time import perf_counter

from app.analysis import context_for, generate_advice
from app.integrations.codex import AnalysisUnavailable

# Preselected priorities for ambiguous synthetic tickets. Never sent to Codex.
# Prefer clearing dependencies, then missed dates, ownership gaps, rework
# and finally imminent sprint deadlines over generic inactivity.
LABELS = {
    "ENG-351": "blocks_work",
    "ENG-355": "blocks_work",
    "ENG-356": "blocked",
    "ENG-363": "unassigned",
    "ENG-367": "overdue",
    "ENG-381": "reopened",
    "ENG-384": "overdue",
    "ENG-389": "sprint_end",
}


def evaluate(labels=LABELS):
    rows = []
    contexts = {key: context_for(key) for key in labels}
    for key, expected in labels.items():
        context = contexts[key]
        options = [r["code"] for r in context["risks"]]
        if len(options) < 2 or expected not in options:
            raise ValueError(f"Check fixture for {key}")
    for key, expected in labels.items():
        context = contexts[key]
        options = [r["code"] for r in context["risks"]]
        row = {"issue": key, "expected": expected, "options": options, "predicted": None}
        started = perf_counter()
        try:
            row["predicted"] = generate_advice(context).risk
        except AnalysisUnavailable:
            row["error"] = "unavailable"
        except ValueError:
            row["error"] = "invalid_response"
        row["seconds"] = round(perf_counter() - started, 3)
        rows.append(row)
    return {
        "cases": len(rows),
        "accepted": sum(r["predicted"] is not None for r in rows),
        "matches": sum(r["predicted"] == r["expected"] for r in rows),
        "first_rule_matches": sum(r["options"][0] == r["expected"] for r in rows),
        "results": rows,
    }


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
