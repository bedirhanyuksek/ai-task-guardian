# Does quota feedback help?

Run `python3 examples/compare_quota.py` and repeat with `--stress`.
Use `--json` for machine-readable totals. No account, model, or network is used.
These are deterministic scenarios with scripted decisions. They cannot measure
prompt compliance, user value, or actual subscription savings.

## Matched inputs

Each policy sees all six orders of three independent, equally valued tasks.
Their estimated costs including checks are (4, 2), (8, 4) and (12, 6) points
in the short and weekly windows. All tasks are marked as usable deliverables.
A common hidden multiplier applies to all tasks in one run.

| Grid | Short | Weekly | Actual / estimated | Other chat after first delivery |
|---|---|---|---|---|
| 720 cases | 8, 12, 16, 24, 36, 50 | 12, 70 | 0.75, 1, 1.5, 2, 3 | 0 or 10 short points |
| 288 stress cases | 10, 17, 27, 43 | 9, 25 | 1.25, 1.75, 2.25 | 0 or 7 short points |

Each decision starts the first fitting task. Costs accrue proportionally until
either window runs out. Finishing exactly at zero counts as completed. Empty
includes exhaustion at a boundary or by another chat. Interrupted counts only
an unfinished task. Idle means no task started. Full means all three finished.
Spent points exclude other chats and are reported separately for each window.

- **initial** models a careful prompt with starting quota, deducting estimates
  and leaving five points in each window.
- **live** applies that rule to fresh quota before each task.
- **guardian** runs the production `select` function after each task with the
  previous and current readings. It reserves at least five points or twice the
  last drop, then stops starting work at ten usable points or less.
- **trial** reserves at least five or twice the unexpected part of the last
  drop, excluding the task estimate. It has no additional stop threshold.
- **buffered** also reserves at least the candidate estimate plus one point
  on top of its cost. It can skip larger tasks for smaller ones.

The two experimental rules exist only in the replay. All feedback is assumed
immediate. The replay omits hook caching, plans with dependencies, work
between readings and the cost of setting up the plan. Repeating with 0.25
additional points per started task in **each** window for Guardian and both
experiments tests sensitivity to hidden overhead. This is an arbitrary stress
assumption. Real overhead could differ and prompt instructions also have costs.

## Results at introduction

Each cell shows completed tasks / interrupted tasks across the grid.

| Policy | 720 | 720 with overhead | 288 stress | 288 with overhead |
|---|---:|---:|---:|---:|
| initial | 858 / 100 | 858 / 100 | 338 / 62 | 338 / 62 |
| live | 826 / 36 | 826 / 36 | 335 / 25 | 335 / 25 |
| guardian | 284 / 10 | 267 / 28 | 104 / 12 | 100 / 16 |
| trial | 766 / 28 | 662 / 102 | 314 / 19 | 292 / 35 |
| buffered | 786 / 0 | 710 / 52 | 314 / 12 | 294 / 28 |

The production planner stayed idle in 480 of 720 cases, including every run
starting at 12 weekly points. Live readings alone reduced interruptions.
The buffered rule completed more individual tasks than production but finished
all three in only 41 of 720 cases versus 64 for live without extra cost.
Exact budget boundaries explain some sharp changes under added cost.
Neither grid represents a population of real users. Before changing defaults,
measure actual overhead and compare against a quota-aware prompt using the
[real-agent protocol](PROTECTED.md#follow-up-with-real-agents).
