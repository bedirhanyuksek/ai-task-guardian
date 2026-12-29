# AI Task Guardian

**Experimental alpha for Codex, Claude Code and Antigravity**

Guardian helps coding agents decide what they can finish before a usage
limit. It checks subscription windows, reserves capacity for verification
and recommends a smaller working milestone when the whole plan no longer fits.

**Evidence so far.** Live Codex quota reads and hook configuration have been
tested locally. Claude Code and Antigravity use simulated inputs in tests.
Real-world savings and completion rates are unmeasured. An agent can ignore
guidance or run out of quota mid-step.

## Start in your project

From this checkout on macOS or Linux, use Python 3.11+ and a signed-in
agent CLI on PATH. Replace the path with a trusted project. No pip install,
MCP setup or API key is required.

```bash
./guardian start /path/to/app
```

Guardian detects Codex, Claude Code and Antigravity, sets up project hooks
with automatic planning, checks their configuration and prints a ready-to-run
monitor command. Open a new chat in the project and review hook permissions
if prompted. In Codex, check `/hooks` or Review hooks if trust is unconfirmed.
Keep this checkout in place while the hooks are installed.

- Add `--dry-run` to preview changes or `--agent codex` to select one client.
- With the optional installed CLI, run `guardian start` in the target directory.
- To remove the handlers, run `./guardian uninstall --project /path/to/app`.

The default setup does not create a protected copy or enable experimental
low-quota selection. [Setup details](docs/SUBSCRIPTIONS.md#automatic-setup)

## Try the planner offline

Run this in the checkout with Python 3.11+. No account, dependencies, or
network access are needed.

```bash
python3 examples/replay_quota.py
```

The same backlog is evaluated against a synthetic decline in weekly quota.
At 40% Guardian defers CSV export. At 31% it keeps storage and a usable task
list together and defers search too. These decisions depend on the estimated
costs and recent usage. The example simulates planning only.

Run `python3 examples/compare_interruptions.py` to compare four scripted Git
workflows under interruption. [Results and limitations](docs/PROTECTED.md#does-protection-beat-a-careful-prompt).

Compare quota strategies with `python3 examples/compare_quota.py`.
[Scenario assumptions and results](docs/QUOTA_EXPERIMENT.md) include shared
account usage, inaccurate estimates and hypothetical planning overhead.

[Help test the alpha](CONTRIBUTING.md) · [Subscription setup](docs/SUBSCRIPTIONS.md) · [Protected mode](docs/PROTECTED.md)

## Agent-assisted planning (experimental)

Describe the feature normally in the new session.
Guardian asks your existing agent to split multi-step work into usable increments
and estimate costs. When the agent writes its plan, Guardian checks the remaining
quota and recommends what to finish first. If the whole request cannot fit,
it can select an independently usable milestone with all its prerequisites.
Deferred requirements stay open. The agent must follow the instructions.
[How auto-plan works and what it costs](docs/SUBSCRIPTIONS.md#agent-assisted-planning)

## Local dashboard

Run `./guardian open` from this checkout or `guardian open` with an installed
CLI. The project list includes local hook installations, ordered by last
observation. Select a project and, if available, a session. A recent reading
indicates hook activity. An idle agent, a long operation and a stopped chat can
all produce an old reading.

Use `./guardian open --project /path/to/app` for a single project or
`./guardian dashboard` to serve without opening a browser. Use the printed URL
if the default port is busy. Install records the project path and agent in
`~/.guardian/projects/`. Uninstall removes that agent's entry. For older
installations repeat the original install command with the same flags to
register them. No filesystem-wide project discovery runs.

The Turkish dashboard refreshes every five seconds while open.
Press Ctrl+C in the server terminal to stop it. Use `--port 0` to choose
an available port. The server only reads project and hook state. It makes
no quota calls. Local processes can read the dashboard while it runs.

The hook retains the latest 240 quota readings and the last guidance sent
per session. Charts begin when collection starts. If the agent stops before
another hook runs, the last measurement becomes stale and may never show zero.
Plan selection is recalculated locally. Guidance is a request to the agent,
not proof it followed the instructions.

## Inspect a running project

```bash
./guardian monitor --project /path/to/app --watch
./guardian monitor --project /path/to/app --audit
```

In an interactive terminal, `--watch` updates the same screen every five
seconds. Press Ctrl+C to return to your previous screen. If the terminal is
small, enlarge it or omit `--watch` for the complete listing. Redirected
output and terminals with `TERM=dumb` receive one plain snapshot.

The monitor expands the newest reading per agent and other recent sessions.
Use `--session ID` with the eight-character ID to focus on one chat, including
its saved steps. Combine it with `--watch` to keep that chat selected.
The saved plan timestamp and last guidance can refer to earlier requests.
A completed plan does not establish that the current request finished.

Audit reads local files only. It counts guidance messages and UTF-8 bytes
since the first recorded emission with this version. Silent hooks and status
lines add nothing. Legacy sessions may only have a last message. These
counters exclude model replies, plan edits and repeated context processing.
Bytes cannot be converted to subscription cost.

Account drops use adjacent readings less than five minutes apart in the latest
continuous measurement period. For an active step, audit also compares the
current estimate with the account drop since its first observed reading.
That reading can predate the step because the hook caches quota. A warning
indicates a shared budget change, not a measured cost for the step. Gaps, missing windows and visible increases are
skipped. Counter and sample periods can differ. Other chats share the same
quota, so overlapping sessions must never be added together or attributed
to Guardian. A single reading gives no consumption estimate.

The terminal refreshes local files every five seconds until Ctrl+C.
Omit `--watch` for one snapshot. No background service or provider query is
required. Hooks update observations on supported events. Long tool runs can
leave readings stale. The displayed plan is recalculated from the local file
and latest sample. Reported progress does not prove a successful build.
The monitor excludes unrelated project sessions and does not allocate quota
between simultaneous chats. Learning skips a sample if another Guardian
session for the same agent has a visible reading in its interval. Untracked
chats, delayed updates and overwritten readings can still distort estimates.

## Try the planner locally

```bash
./guardian plan examples/subscription_plan.json --remaining '{"primary":80,"secondary":22}'
```

This offline example keeps storage, listing and CSV export and defers search.
Use `--agent codex` instead of `--remaining` to preview the same estimates
against your signed-in account. [How to use a plan with hooks or MCP](docs/SUBSCRIPTIONS.md#optional-structured-plans)

Guardian can [learn local cost estimates](docs/SUBSCRIPTIONS.md#learning-from-completed-steps)
from repeated tasks. After three usable samples for a group it estimates each
visible window separately. New groups still need initial estimates.

## Protect a working version (experimental)

Run from this checkout with Python 3.11+ and Git on macOS or Linux.
Use a trusted project with an existing commit and a local acceptance test.
Replace the check and path with your own. Omit `--agent codex` to use Git
verification without any subscription hooks, or select `claude` or `antigravity`.

```bash
./guardian protect --project /path/to/app --check "python3 -m pytest" --agent codex
```

Open **/path/to/app-guardian** in your agent. Work in small, usable commits.
The original stays untouched. Each commit triggers a local check in a fresh
export. The last passing revision survives unfinished edits, failed checks,
and abrupt session stops. Inspect or deliver it into a new directory with

```bash
./guardian verified --project /path/to/app-guardian
./guardian deliver --project /path/to/app-guardian --output /path/to/app-ready
```

[Protected workflow and limitations](docs/PROTECTED.md)

## Manual hook options

For hooks without automatic planning use the lower-level install command.

```bash
./guardian install --project /path/to/your/project
```

Start a new session in the target project and review the hook permissions.
Omit `--project` for the current directory. Use `./guardian doctor` to check
the current project or `./guardian uninstall` to remove its handlers.
For one client, use e.g. `./guardian install codex`. Add `--dry-run` to preview.

The subscription hooks make no additional model calls. Guidance and plan
updates consume some context. Optional API providers are separate.

## Optional CLI demo

Install the development dependencies from the repository root and run the offline demo.

```bash
python3 -m pip install -e ".[dev]"
./guardian demo --budget 12000
```

Simulate a custom plan and resume with the mock provider:

```bash
./guardian run --plan examples/sample_plan.json --budget 8500
./guardian resume --execute --budget 25000
```

## Optional MCP integration

`./guardian setup` automatically detects and registers `ai-task-guardian` in Antigravity, Cursor, Claude Code, or Claude Desktop. You can also run:

```bash
./guardian install-mcp
```

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full system architecture, adaptive mode rules, and data models.

## License

MIT — see [LICENSE](LICENSE).
