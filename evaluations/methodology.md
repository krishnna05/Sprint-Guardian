# Sprint Guardian evaluation

Run from the repository root with development dependencies installed.

| Command | What it measures |
| --- | --- |
| `python -m evaluations.policy` | Offline policy agreement on synthetic boundary cases |
| `python -m evaluations.codex_eval` | Eight fresh calls to the signed-in Codex CLI using synthetic data |
| `python -m benchmarks.sprints` | Local wall time for the allocation and health functions |

The standard pytest job checks policy agreement, failure accounting and timing arithmetic. It never requires a model login. The live evaluation bypasses the dashboard cache and may consume account usage.

## Policy coverage

The [policy run](policy_results.json) covers 512 combinations of primary availability, assignment permission, WIP, current load, ticket estimate and backup permission. A strong primary and weaker backup have fixed ownership signals. Manual review is the expected answer in 308 cases. The suite checks both agreement and proposed assignments that breach eligibility rules.

Another 288 combinations vary status, update age, assignment, due date and reopening. Exact agreement requires the entire risk set to match. Precision and recall pool individual risk flags across cases. This matrix excludes dependencies and sprint-end warnings, which have separate unit tests. These checks verify specified behavior on generated inputs. They do not establish accuracy on real teams.

## Model comparison

The [Codex run](codex_results.json) used the signed-in CLI default model. Each example offers two or three detected risks. The evaluation compares one chosen risk with a developer-defined priority label. Missing or invalid responses count as misses. The labels are never sent to the model. The baseline takes the first risk in the engine's existing severity order.

All eight responses passed schema and identifier checks. Codex matched 5/8 labels and the baseline matched 7/8. On ENG-351 and ENG-355 Codex emphasized inactivity over downstream dependencies. On ENG-389 both methods emphasized inactivity over the approaching deadline.

The prompt asks for one relevant risk and does not specify the evaluation's priority order. This small comparison measures agreement with that order only. It does not measure the factual accuracy or usefulness of the generated prose. Keep the deterministic ordering and evaluate any revised prioritization prompt on new, independently labeled examples.

## Performance

The [timing run](../benchmarks/results.json) uses five warmups, then 100 allocation calls or 20 health calls per size. The median and nearest-rank p95 cover one complete function call. Allocation uses 50 active sprint issues, 10 members and 50 historical issues. Health uses a repeated 50-issue mix with unique keys and remapped dependencies in one synthetic sprint.

Inputs are built before timing. Measurements include result construction and exclude Jira, PostgreSQL, HTTP, Codex and fixture generation. The largest health case took 642 ms at the median and 802 ms at p95 on this machine. This is a local stress test. It does not measure concurrent service throughput or production latency.
