"""Run python -m benchmarks.sprints. Time the engines, excluding I/O and fixture creation."""

import json
import platform
from math import ceil
from statistics import median
from time import perf_counter_ns

from app.core.allocation import plan_sprint
from app.core.health import inspect_sprint
from app.integrations.mock_jira import AS_OF, SPRINT_END, MockJira, demo_candidates


def measure(operation, count):
    samples = []
    for _ in range(5):
        operation()
    for _ in range(count):
        start = perf_counter_ns()
        operation()
        samples.append(perf_counter_ns() - start)
    samples.sort()
    return {
        "calls": count,
        "p50_ms": round(median(samples) / 1e6, 4),
        "p95_ms": round(samples[ceil(0.95 * count) - 1] / 1e6, 4),
        "calls_per_second": round(count * 1e9 / sum(samples), 1),
    }


def benchmark():
    reader = MockJira()
    sprint = reader.search(scope="active").issues
    history = reader.search(scope="closed", offset=300).issues

    def allocate():
        return plan_sprint(
            sprint,
            demo_candidates(None, sprint, []),
            lambda issue: demo_candidates(issue, [], history),
        )

    results = {
        "python": platform.python_version(),
        "os": platform.system(),
        "allocation_50_issues_10_members": measure(allocate, 100),
        "health": {},
    }
    for size in (500, 10_000, 100_000):
        # Replicate issue mix and remap dependencies inside each 50-issue group.
        rows = [
            issue.model_copy(
                update={
                    "key": f"{group}-{issue.key}",
                    "blocked_by": f"{group}-{issue.blocked_by}" if issue.blocked_by else None,
                }
            )
            for group in range(size // len(sprint))
            for issue in sprint
        ]

        def inspect(rows=rows):
            return inspect_sprint(rows, as_of=AS_OF, sprint_end=SPRINT_END)

        sample = inspect()
        if sample.total != size or sample.risk_counts["blocked"] != size // 10:
            raise ValueError("Unexpected benchmark fixture")
        del sample
        results["health"][size] = measure(inspect, 20)
        del inspect, rows
    return results


if __name__ == "__main__":
    print(json.dumps(benchmark(), indent=2))
