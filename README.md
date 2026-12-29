# AI Task Guardian

Guardian helps coding agents plan work around your remaining subscription quota.

Suppose you ask for a task list with search and CSV export. If quota runs
low, Guardian can suggest finishing and testing the list first. Search
and export stay on the plan for later.

**Experimental alpha.** Guardian has been tested in live Codex sessions. Tests for
Claude Code and Antigravity use simulated inputs.

## Get started

Use macOS or Linux, Python 3.11+ and a signed-in agent CLI on your PATH.
From this checkout, point Guardian at a project you trust.

```bash
./guardian start /path/to/app
```

This installs project hooks for detected agents and enables automatic
planning. Add `--agent codex` to select one agent or `--dry-run` to preview
changes. Keep this checkout in place while the hooks are installed.

Open a new chat in your project, review any hook permissions and describe
your task as usual. To follow along in a terminal, run

```bash
./guardian monitor --project /path/to/app --watch
```

Press Ctrl+C to exit. To remove the hooks, run
`./guardian uninstall --project /path/to/app`.

## What to expect

The hooks read quota updates from your client. They need no API key and
make no extra model calls. Planning still uses some chat context.
Guardian asks the agent to stop when the requested work is done.

Other chats can spend the same quota. Estimates can be wrong, and an agent
can still stop mid-task. For a separate Git copy that keeps the last revision
to pass your checks, opt into [protected mode](docs/PROTECTED.md).

To try the planner without changing a project, run
`python3 examples/replay_quota.py` with simulated quota readings.

[Setup and troubleshooting](docs/SUBSCRIPTIONS.md) ·
[Monitoring](docs/MONITORING.md) ·
[Contributing](CONTRIBUTING.md) ·
[MIT license](LICENSE)
