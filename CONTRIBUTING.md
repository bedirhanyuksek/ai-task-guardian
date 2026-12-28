# Contributing to AI Task Guardian

## Help test the alpha

Try `python3 examples/replay_quota.py` offline. To add a scenario, use a
synthetic quota trace and assert which requirements stay open. We especially
welcome Claude Code and Antigravity fixtures with invented values and tests
for resets, overlapping sessions and unexpected interruptions.

For real-world feedback, report the client version, operating system, task,
starting and ending percentages by window, expected and actual plan, and
which acceptance checks passed. Include deferred requirements and estimate
how many extra agent turns Guardian caused. Do not attach raw transcripts,
credentials, account identifiers or private project files.

To compare with and without Guardian, use the same starting commit, model,
task, and acceptance checks in separate copies. Record both runs, including
failures. A reduced scope counts as partial even if its tests pass.

## Development Rules

1. **Test every module independently**: Run `pytest` after every meaningful change.
2. **Never fabricate telemetry or test results**: Clearly distinguish `EXACT`, `HEADER_DERIVED`, `ESTIMATED`, and `UNKNOWN` resource states. Never mark a task `COMPLETED` when verification fails.
3. **No hardcoded secrets**: Always read API keys from environment variables (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`).
4. **Atomic persistence**: Any new state files must use atomic write patterns (`temp` -> `fsync` -> `os.replace`) and checksum verification.

## Running Tests

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -e ".[dev]"
python3 -m pytest
```
