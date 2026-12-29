# Subscription hooks (experimental)

The hooks use an existing signed-in client. Guardian makes no model requests and
needs no API key. The client still consumes quota and follows its own billing
settings. Disable overages in the client if you want included usage only.

## Automatic setup

Run `./guardian start /path/to/project` from the checkout. The default target
is the current directory. This enables automatic planning for every detected
client and registers the project locally. Add `--agent codex`, `--agent claude`
or `--agent antigravity` to limit setup. Use `--dry-run` for a read-only preview.
An existing experimental limited-mode preference is preserved. The command
does not start an agent task, a watcher or a background server.

Each client is configured independently. A conflict produces an error and
a nonzero exit status. Successfully configured clients remain installed.
The check confirms configuration and reports Codex trust when available.
Review unconfirmed permissions in your client. Start a new chat in the
project and use the printed monitor command to check for real hook activity.

### Manual hook options

Run `./guardian install --project /path/to/project` to configure clients found
on PATH. Use `./guardian install claude codex --project /path/to/project` to
limit the selection. Add `--dry-run` to preview. Existing JSON entries are
preserved. Conflicting status lines or malformed files require manual setup.
The installer rewrites JSON formatting, so review any changes before committing.
Keep the checkout and Python interpreter at their original paths.

Use `./guardian doctor --project /path/to/project` to check registration and
CLI availability. For Codex, doctor also queries the local app server's hooks/list method.
It compares both event names, exact commands and project file paths.
Unavailable or incomplete results leave trust unconfirmed.
Trust does not prove hook execution in a running conversation.
Doctor does not test quota or authentication.
Run `./guardian uninstall --project /path/to/project` before moving the checkout.
It removes matching handlers and may leave an empty JSON object.

## Agent-assisted planning

Use `./guardian install codex --auto-plan --project /path/to/app` or substitute
`claude` or `antigravity`. In protected mode add `--auto-plan` alongside
`--agent codex` when creating the copy. Run `doctor` against the target to
check the mode. Reinstall without the flag to revert to quiet hooks.

The first eligible session or prompt event gives the agent a short plan
schema and a path under `.guardian/plans/` based on its hashed session ID.
Even a short question can receive the initial instruction. Guardian leaves
task classification to the existing agent and asks it to skip planning for
questions and single edits under the default policy. Completing the plan
prompts the agent to report checks and stop. Remaining quota does not create
additional tasks.
With Codex and Claude Code, submitting a new prompt after completion marks
the old automatic plan as previous. Guardian leaves that file intact and
sends one short reminder per finished plan when quota permits. The agent
decides whether the request warrants replacing the plan. A question can
trigger that reminder. A subsequent request may still have no plan if the
agent ignores it. Open plans and manual plans stay in place. Antigravity
model invocations do not indicate a new user prompt and skip this behavior.
Guidance costs context, and agent-written files and checks consume normal
usage. With the experimental `--limited` option and two to ten points after reserves, Guardian can send a
short low-quota planning instruction instead, including for a single edit.
It skips planning below two usable points or while closing work.
A manual `.guardian/subscription-plan.json` takes precedence across sessions.

For a smoke test ask the agent to build a task list with persistent storage,
then add search and an optional CSV export. Look for a local plan file,
an ordered set of selected steps, and status updates after checks. The agent
decides how to split the request. Keep the working directory stable during
the session. Each session has its own file. Exclude `.guardian/` from Git.
Plans may contain task details. Guardian does not require a remote model of
its own or a second account.

If the agent ignores the instruction or cannot write files, only ordinary
quota guidance remains. Estimated costs are provisional. Mark a deliverable
only when its prerequisites and tests make it useful independently.
This mode does not isolate changes by itself. See [protected mode](PROTECTED.md).

Run `python3 examples/preview_auto_plan.py` from this checkout for a local
Codex smoke test. It exercises installed hook commands against live quota
using synthetic events and a sample plan in a temporary directory. It does
not run an agent or measure whether a real feature was finished.

## Manual setup

Run these commands from a trusted checkout with Python 3.11+ on macOS or Linux.
The standalone hook uses only the standard library. Pick the client you use.

| Command to print configuration | Destination in the project where the agent works |
|---|---|
| `python3 src/task_guardian/subscriptions.py codex config` | `.codex/hooks.json` |
| `python3 src/task_guardian/subscriptions.py claude config` | `.claude/settings.local.json` |
| `python3 src/task_guardian/subscriptions.py antigravity config` | `.agents/hooks.json` |

Review the printed JSON. Create a missing file or merge the entries into the
existing configuration, appending event handlers to any existing arrays. Do not
overwrite other hooks. Claude has one statusLine command. If you already use
one, forward the same stdin JSON to both commands from your existing status
script. The generated commands contain absolute paths. Regenerate after moving
the checkout and keep machine-specific paths out of version control.

Start a new trusted session and review hook permissions. Remove the added
handlers and restore any previous statusLine to uninstall. The older
`./guardian setup` command registers MCP only.

## Check the source

- **Codex** — Run `python3 src/task_guardian/subscriptions.py codex check`.
  Reads the default primary and secondary windows via the local Codex app
  server's account/rateLimits/read. Requires the signed-in CLI in the hook's
  PATH and the same account as the client. Specialized model buckets may differ.
  [Hook reference](https://learn.chatgpt.com/docs/hooks)
- **Claude Code** — Look for Guardian in the terminal status line after a model
  response. The five-hour and seven-day windows may be absent depending on
  subscription and client. No statusLine input means unknown.
  [Status line](https://code.claude.com/docs/en/statusline)
- **Antigravity** — Run `python3 src/task_guardian/subscriptions.py antigravity check`.
  Requires a signed-in `agy` on PATH. Compare the result with
  [agy usage --json](https://antigravity.google/docs/cli/commands/usage/).
  The parser is provisional. It recognizes explicit remaining fractions and
  percentages across groups, so an unrelated exhausted group may narrow work.
  Unsupported shapes give unknown. [Hooks](https://antigravity.google/docs/hooks/)

## Behavior and limits

Codex and Claude receive plan guidance on prompt submission and after tool use
when the mode changes. Antigravity gets it at session start and before model
invocations on mode changes. Codex and Antigravity poll at most once per
30 seconds per session, on demand. Parallel events share a local lock. Claude samples expire after
120 seconds. Local files under ~/.guardian/subscriptions store window values,
timestamps and modes keyed by a hash of the agent and session ID. Delete those
files to clear history. The hooks don't save prompts or model responses.

Each observed window reserves the larger of five percentage points or twice
its latest observed drop. The smallest resulting margin selects a strategy.
Above 30 points, prioritize dependencies. At 30 or below, narrow to a usable
increment. At 10 or below, finish and test the current unit unless a structured plan
qualifies for one limited outcome with explicit opt-in. With at most 5
raw points remaining, verify and report immediately. Without a plan, unknown quota sends no guidance and never clears a previous restriction.
A return to normal sends one short recovery message. These are heuristics. Window percentages have
different denominators and cannot predict the cost of a particular task.

## Experimental low-quota selection

To allow a small tested outcome at low quota, install with
`./guardian install codex --auto-plan --limited --project /path/to/app`.
Repeat the same install without `--limited` to disable it. This preference
lives in the local project registry per agent. Keep the other install flags
unchanged to preserve hook commands. Check with `./guardian doctor`.
For a one-off preview add `--limited` to `./guardian plan`. Previews and
MCP default to the conservative policy. The option needs a structured plan.

Underestimated costs or parallel consumption can interrupt even a small
outcome. In the [extreme replay](QUOTA_EXPERIMENT.md), interruptions increased.
Avoid enabling this policy when estimates are unreliable.

## Optional structured plans

Preview the [sample plan](../examples/subscription_plan.json) without installing
hooks. The first command uses synthetic readings. The second queries the
signed-in Codex CLI without a model call. Antigravity also supports preview
via `--agent antigravity`. Claude Code supplies readings through its status line.

```bash
./guardian plan examples/subscription_plan.json --remaining '{"primary":80,"secondary":22}'
./guardian plan examples/subscription_plan.json --agent codex
```

The sample costs are illustrative. Estimate each step in **percentage points**
per window, including tests. Codex uses primary and secondary. Claude uses
five_hour and seven_day. Explicit costs require matching window names.
A "*" key provides a fallback estimate for each other observed window.
It cannot account for invisible windows. Provide an initial estimate for
each new kind of work. Guardian never converts tokens into percentages.

- **full** means all outstanding tasks fit the estimate.
- **core** prioritizes required steps with all dependencies, then adds optional
  work in file order when its remaining prerequisites also fit. Order optional
  steps by importance. This is a greedy selection.
- **partial** applies when the required scope exceeds the estimated budget.
  Mark a step with `"deliverable": true` only if it yields a usable, testable
  result together with its prerequisites. Guardian checks the whole bundle
  before starting. Deferred requirements stay outstanding.
- **blocked** means no viable selection. Review estimates and required scope.
- **limited** selects at most one required deliverable in file order, including
  all unfinished dependencies. In each window the estimate must fit the usual
  margin and three times the estimate plus one point must fit the raw balance.
  With 8 points left and no recent drop, a two-point outcome fits, a three-point
  outcome does not. This is a stress assumption, not a prediction. Active work
  takes priority. The session hook waits for a new reading (**refresh**) before
  recommending another bundle. The standalone preview has no session state.
- **finish** allows only a current unit. **close** recommends verification now.
- **unknown** means there is no reading. **complete** follows declared statuses.

### Normal chat hooks

Place a reviewed project-specific plan at `.guardian/subscription-plan.json`
under the hook's working directory. Use stable, short step IDs and set
`status` to `pending`, `in_progress` or `completed`. The agent or user updates
this file after verification. Hooks recompute the next step on supported events
and suppress identical guidance. A changed plan can add context even at high
quota. This guidance is advisory. If no plan exists, the simpler threshold
rules still apply. Protected mode uses a separate copy, so put the plan there.

### MCP sessions

Pass the steps from the plan to `guardian_start_session` with pending status.
A step with `quota_cost` or `cost_group` activates subscription planning. Use
`guardian_next_step` with `agent` and the hook's `agent_session_id` (defaults
to the MCP session ID). Both processes must share the same home directory.
Missing or stale readings give no authorization to start work. Each next-step
request uses the hook cache, with no additional model or quota calls.
A separate token limit applies only if explicitly configured. Legacy plans
without either field keep their original token-based policy.

Use `guardian_complete_step` with `verify=true` for steps requiring pytest.
MCP tracks progress in its checkpoints, independently of the file used by
normal chat hooks. Choose one progress source to avoid conflicting guidance.
Guardian cannot prevent actions outside its own tools, reserve provider
capacity or guarantee completion. Test on a disposable project first.

## Learning from completed steps

Use a stable `cost_group` for comparably sized tasks in one project.
For example, a plan can contain this step.

```json
{"step_id":"signup","title":"Add signup form","cost_group":"small-form","quota_cost":{"primary":8,"secondary":3}}
```

Start with estimates for new groups. Without a group, history matches the
exact step ID and title. A normal chat hook must observe `in_progress` and
later `completed` in the plan. These are declared statuses. For MCP sessions,
only a successful check between step admission and completion can produce a
sample. The MCP server must remain running throughout the step. Do not track
a single task with both mechanisms.

Guardian reuses cached readings. It does not poll more frequently to learn.
A usable sample requires separate readings, the same visible windows, and
a positive drop in every window with some quota still remaining. Guardian
rejects detected resets, readings over an hour apart, and overlapping recorded
intervals for one agent. Short steps can go unmeasured. Other sessions,
delayed counters, account or model changes, and unobserved resets can skew
measurements. This is an estimate of observed consumption, not billing data.

After three matching observations the planner uses the nearest-rank 80th
percentile per window, taking the larger of that value and any supplied
estimate. You can then omit `quota_cost` for similar work. With insufficient
history and no estimate, the planner defers the step. A missing required
estimate blocks new work. Preview using only cached local history with

```bash
./guardian plan /path/to/plan.json --project /path/to/app --history-agent codex --remaining '{"primary":80,"secondary":22}'
```

Inspect `learned` for sample counts and predictions, and `missing_costs` for
steps without initial or learned costs. A live preview uses the chosen
agent's history automatically. The project path defaults to the current
directory. Protected copies have their own history.

The local database `~/.guardian/subscriptions/costs.sqlite3` retains up to
20 rows per agent and hashed project/group key. Rows contain time intervals
and percentage drops or an exclusion marker. To reset learning, close the
clients and move this database out of the directory. No history is uploaded.
