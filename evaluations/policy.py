"""Offline labeled boundary cases. Run python -m evaluations.policy."""

import json
from datetime import timedelta
from itertools import product

from app.core.health import inspect_sprint
from app.core.ownership import Candidate, recommend
from app.integrations.mock_jira import AS_OF, MockJira


def ownership_cases():
    # Independent eligibility labels on either side of each capacity boundary.
    for allowed, available, wip, load, estimate, backup in product(
        (True, False),
        (True, False),
        (0, 2, 3, 4),
        (None, 0, 7, 8),
        (None, 1, 3, 5),
        (True, False),
    ):
        primary = Candidate(
            account_id="primary",
            allowed=allowed,
            available=available,
            wip=wip,
            wip_limit=3,
            assigned_points=load,
            capacity=10,
            component=True,
            skill=True,
            label=True,
        )
        alternate = Candidate(
            account_id="backup",
            allowed=backup,
            available=True,
            wip=0,
            wip_limit=3,
            assigned_points=0,
            capacity=10,
            backup=True,
            skill=True,
        )
        expected = None
        if estimate is not None:
            if allowed and available and wip < 3 and load is not None and load + estimate <= 10:
                expected = "primary"
            elif backup:
                expected = "backup"
        yield primary, alternate, estimate, expected


def evaluate_ownership():
    cases = matches = violations = abstentions = 0
    for primary, alternate, estimate, expected in ownership_cases():
        result = recommend([primary, alternate], points=estimate)
        cases += 1
        matches += result.proposed_owner == expected
        abstentions += result.proposed_owner is None
        if result.proposed_owner:
            candidate = {"primary": primary, "backup": alternate}[result.proposed_owner]
            violations += (
                not candidate.allowed
                or not candidate.available
                or candidate.wip >= candidate.wip_limit
                or candidate.assigned_points is None
                or estimate is None
                or candidate.assigned_points + estimate > candidate.capacity
            )
    return {
        "cases": cases,
        "matches": matches,
        "violations": violations,
        "abstentions": abstentions,
    }


def evaluate_risks():
    base = MockJira().search(scope="active", limit=1).issues[0]
    stale_codes = {"In Review": "stale_review", "Testing": "stale_testing"}
    tp = fp = fn = exact = cases = 0
    for status, age, assigned, due, reopened in product(
        ("Done", "To Do", "In Progress", "Blocked", "Testing", "In Review"),
        (0, 2, 3, 7),
        (True, False),
        (-1, 0, 1),
        (True, False),
    ):
        issue = base.model_copy(
            update={
                "status": status,
                "updated_at": AS_OF - timedelta(days=age),
                "assignee_id": "primary" if assigned else None,
                "reopened": reopened,
                "due_date": AS_OF.date() + timedelta(days=due),
            }
        )
        expected = set()
        if status != "Done":
            if status == "Blocked":
                expected.add("blocked")
            if age in (3, 7):
                expected.add(stale_codes.get(status, "stale"))
            if not assigned:
                expected.add("unassigned")
            if due == -1:
                expected.add("overdue")
            if reopened:
                expected.add("reopened")
        report = inspect_sprint([issue], as_of=AS_OF, sprint_end=AS_OF.date() + timedelta(days=5))
        actual = set(report.risk_counts)
        tp += len(actual & expected)
        fp += len(actual - expected)
        fn += len(expected - actual)
        cases += 1
        exact += actual == expected
    return {
        "cases": cases,
        "exact": exact,
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "precision": tp / (tp + fp) if tp + fp else 0,
        "recall": tp / (tp + fn),
    }


if __name__ == "__main__":
    print(json.dumps({"ownership": evaluate_ownership(), "risks": evaluate_risks()}, indent=2))
