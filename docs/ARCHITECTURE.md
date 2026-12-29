# How Guardian works

## Subscription hooks

1. `hook_setup.py` registers project hooks and records the project locally.
2. `subscriptions.py` handles client events and caches account readings by
   session. The existing agent writes the plan and reports progress.
3. `quota_plan.py` checks dependencies and estimated costs against each quota
   window. `cost_history.py` stores local observations for repeated tasks.
4. The hook sends guidance when the plan or quota strategy changes.
   `monitor.py` and `dashboard.py` display the local records.

[Subscription setup](SUBSCRIPTIONS.md) covers client differences, planning
rules and telemetry limits. See [quota experiments](QUOTA_EXPERIMENT.md)
for simulated comparisons.

## Optional verification

`protected.py` creates a separate Git repository. A post-commit hook checks
a fresh export of the commit and records passing revisions in local Git refs.
The planner can use those refs to check milestone progress. [Protected mode](PROTECTED.md)
explains what survives an interruption.

## Token budgets and MCP

The optional Python CLI also has a token-budget engine. Its tracker,
policy and planner use a configured budget, provider telemetry and task
estimates. Checkpoints include checksums and can include Git patches.
A token budget is independent of subscription percentages.

After installing the [development dependencies](../CONTRIBUTING.md), try
the mock provider in a disposable project.

```bash
./guardian demo --budget 12000
./guardian run --plan examples/sample_plan.json --budget 8500
./guardian resume --execute --budget 25000
```

For MCP clients, inspect `./guardian install-mcp --help` before registering
the server. The separate `./guardian setup` command initializes local engine
state and registers MCP. Subscription hooks work without either command.
