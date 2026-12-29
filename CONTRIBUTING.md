# Contributing to AI Task Guardian

## Try a small change

Run `python3 examples/replay_quota.py` to see how a falling quota changes
the plan. A useful first contribution is a test for a missed case, such as
a quota reset or two chats sharing a limit. Please use invented data for
client fixtures. Claude Code and Antigravity examples are especially useful.

## Report a problem

Include your operating system, client version, what you asked the agent
to do and what happened. For planning issues, include the starting and
ending quota for each window, any deferred work and which checks passed.
Leave out credentials, account IDs, transcripts and private project files.

For comparisons, keep the starting commit, model, task and acceptance
checks the same. Include failed runs and distinguish partial deliveries
from completed requests. See [the comparison method](docs/PROTECTED.md#follow-up-with-real-agents).

## Run the tests

Use Python 3.11+ and Git from the repository root.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -e ".[dev]"
python3 -m pytest
```

Keep estimates separate from measured usage. Mark a task complete only
after its checks pass. Read API keys from the environment. For new state
files, use atomic writes with a temporary file, fsync, replacement and
checksum verification.

[How Guardian works](docs/ARCHITECTURE.md)
