# Contributing to AI Task Guardian

Thank you for your interest in contributing!

## Development Rules

1. **Test every module independently**: Run `pytest` after every meaningful change.
2. **Never fabricate telemetry or test results**: Clearly distinguish `EXACT`, `HEADER_DERIVED`, `ESTIMATED`, and `UNKNOWN` resource states. Never mark a task `COMPLETED` when verification fails.
3. **No hardcoded secrets**: Always read API keys from environment variables (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`).
4. **Atomic persistence**: Any new state files must use atomic write patterns (`temp` -> `fsync` -> `os.replace`) and checksum verification.

## Running Tests

```bash
python3 -m pytest
```
