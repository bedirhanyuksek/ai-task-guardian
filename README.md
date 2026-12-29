# AI Task Guardian

Guardian helps Codex, Claude Code and Antigravity plan work around your remaining subscription quota.

![Terminal replay showing Guardian narrowing a task list project as weekly quota falls from 50% to 5%](docs/assets/quota-replay.gif)

## How it works

Suppose you ask your agent to build a task list with search and CSV export.
Guardian asks the agent to split the work into useful steps and estimate
what each one costs, including tests. As quota readings change, Guardian
checks which steps still fit together.

Here's how the same request plays out in the offline demo.

| Weekly quota left | What Guardian recommends |
| --- | --- |
| 50% | Build the list, search and CSV export. |
| 40% | Keep search and save CSV export for later. |
| 31% | Finish a list that can save and reload tasks. Defer search and export. |
| 22% | Quota is falling quickly. Finish work already in progress. |
| 5% | Stop editing, check the changes and report what's left. |

These decisions depend on the estimates and recent usage. To replay the
example locally without an account or project changes, run

```bash
python3 examples/replay_quota.py --watch
```

## Get started

Use Python 3.11+ and a signed-in agent CLI on your PATH. On macOS or Linux,
run this from the Guardian checkout and choose a project you trust.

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

### Windows preview

From PowerShell in the Guardian checkout, try the offline demo first.

```powershell
python -X utf8 guardian.py demo
```

For a project, use `python -X utf8 guardian.py start "C:\Projects\My App"`.
Native Windows support is experimental. See the [Windows guide](docs/WINDOWS.md)
for setup, monitoring and limitations.

## What to expect

**Experimental alpha.** Guardian has been tested in live Codex sessions.
Claude Code and Antigravity have only been tested with simulated inputs.

The hooks read quota updates from your client. They need no API key and
make no extra model calls. Planning still uses some chat context.
Guardian asks the agent to stop when the requested work is done.

Other chats can spend the same quota. Estimates can be wrong, and an agent
can still stop mid-task. For a separate Git copy that keeps the last revision
to pass your checks, opt into [protected mode](docs/PROTECTED.md).

The monitor shows the last quota reading, the agent's reported progress
and which steps Guardian recommends deferring. It reads local files, so a
long tool run can leave the display briefly out of date. Guardian can also
[learn from repeated tasks](docs/SUBSCRIPTIONS.md#learning-from-completed-steps)
once it has enough local observations.

[Setup and troubleshooting](docs/SUBSCRIPTIONS.md) ·
[Monitoring](docs/MONITORING.md) ·
[Contributing](CONTRIBUTING.md) ·
[MIT license](LICENSE)
