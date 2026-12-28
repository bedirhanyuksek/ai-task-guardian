# Subscription hooks (experimental)

The hooks use an existing signed-in client. Guardian makes no model requests and
needs no API key. The client still consumes quota and follows its own billing
settings. Disable overages in the client if you want included usage only.

## Automatic setup

Run `./guardian install --project /path/to/project` to configure clients found
on PATH. Use `./guardian install claude codex --project /path/to/project` to
limit the selection. Add `--dry-run` to preview. Existing JSON entries are
preserved. Conflicting status lines or malformed files require manual setup.
The installer rewrites JSON formatting, so review any changes before committing.
Keep the checkout and Python interpreter at their original paths.

Use `./guardian doctor --project /path/to/project` to check registration and
CLI availability. This does not test authentication, hook trust or quota.
Run `./guardian uninstall --project /path/to/project` before moving the checkout.
It removes matching handlers and may leave an empty JSON object.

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
increment. At 10 or below, finish and test the current unit. With at most 5
raw points remaining, verify and report immediately. Unknown quota sends no guidance and never clears a previous restriction.
A return to normal sends one short recovery message. These are heuristics. Window percentages have
different denominators and cannot predict the cost of a particular task.

This version asks the agent to revise its plan. It does not enforce tool
decisions, persist a dependency graph, predict per-task costs, or guarantee
completion. The MCP token-budget engine runs separately. Test on a disposable
project before relying on these hooks.
