# AI Task Guardian

**Adaptive AI Execution & Intelligent Task Completion Engine**

> *Plan around usage limits and finish working increments.*

## Quick start for Codex without hook setup

From this checkout on macOS or Linux with Python 3.11+ and a signed-in Codex CLI:

```bash
./guardian install --lite --project /path/to/app
```

Start a new chat in the target project. Lite adds a small section to
`AGENTS.md` asking Codex to check quota before multi-step work and expensive
milestones. No hook review is needed. The agent decides when to run the
command and ordinary command approvals may still apply. Lite does not
monitor each tool or maintain a structured plan. The instructions contain
local paths. Review before sharing them.

Use `./guardian doctor codex --project /path/to/app` to check setup.
Remove Lite with `./guardian uninstall --lite --project /path/to/app`
before switching to hooks. Keep the Guardian checkout at the same path.

## Agent-assisted planning (experimental)

Install in a trusted project on macOS or Linux with Python 3.11+ and the
signed-in agent CLI on PATH. Choose `codex`, `claude` or `antigravity`.

```bash
./guardian install codex --auto-plan --project /path/to/app
```

Start a new session, review hook permissions and describe the feature normally.
Guardian asks your existing agent to split multi-step work into usable increments
and estimate costs. When the agent writes its plan, Guardian checks the remaining
quota and recommends what to finish first. If the whole request cannot fit,
it can select an independently usable milestone with all its prerequisites.
Deferred requirements stay open. The agent must follow the instructions.
[How auto-plan works and what it costs](docs/SUBSCRIPTIONS.md#agent-assisted-planning)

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

## Quick start · Subscription hooks (experimental)

On macOS or Linux with Python 3.11+, run this from a trusted checkout.
No pip install, MCP setup, or API key is required for hooks.

```bash
./guardian install --project /path/to/your/project
```

Start a new session in the target project and review the hook permissions.
Omit `--project` for the current directory. Use `./guardian doctor` to check
the current project or `./guardian uninstall` to remove its handlers.
For one client, use e.g. `./guardian install codex`. Add `--dry-run` to preview.

Guardian makes no model calls. With auto-plan off and no structured plan or protected mode it stays silent at normal quota and sends short
instructions when the strategy changes. Those instructions can consume context
and affect the work the agent does. Net subscription savings are unmeasured.


[Set up the subscription hooks](docs/SUBSCRIPTIONS.md) for Codex, Claude Code
or Antigravity. They send adaptive planning guidance to the agent. Live quota
reading has been checked with Codex. Claude Code and Antigravity have fixture
tests only. No client hooks are installed by the MCP setup command.
Completion is not guaranteed.

AI Task Guardian is an open-source execution management engine designed to prevent AI coding agents and LLM workflows from leaving tasks half-finished when token, context, or rate limits tighten.

## Key Features

- **Adaptive Execution Engine**: Dynamically transitions across `normal`, `resource_optimization`, `completion_priority`, and `safe_shutdown` modes using budget runway, context window pressure, rate-limit headroom, and failure anomaly signals—with hysteresis and monotonic narrowing.
- **Honest Resource Telemetry**: Strictly separates `exact`, `header_derived`, `estimated`, and `unknown` quota telemetry. Never fabricates unknown provider quotas and always reserves an untouched **Shutdown Reserve**.
- **Atomic Smart Checkpointing**: Persists full project state (steps, modified files, Git diff patches, test results, technical decisions, resume instructions) using temp-file + `fsync` + `os.replace`, SHA-256 checksums, and SQLite WAL indexing.
- **Corruption-Resilient Recovery**: Automatically detects tampered or truncated checkpoints and falls back to the latest valid checkpoint.
- **Verification Gate**: Refuses to mark any verification-required step as `completed` if tests or builds fail.
- **Modular Provider Adapters**: Includes `MockProvider` (offline simulation/testing), `AnthropicProvider`, and `OpenAIProvider` with explicit capability declarations.
- **Typer CLI & MCP Server**: `guardian init`, `run`, `status`, `checkpoint`, `resume`, `report`, `demo`, `mcp`, and `mcp-config`.

## Optional CLI demo

After installing the dependencies, run the offline demo:

```bash
cd ai-task-guardian
./guardian demo --budget 12000
```

Simulate a custom plan and resume with the mock provider:

```bash
./guardian run --plan examples/sample_plan.json --budget 8500
./guardian resume --execute --budget 25000
```

Optional editable install (exposes global `guardian` and `guardian-mcp` commands):

```bash
python3 -m pip install -e ".[dev]"
pytest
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
