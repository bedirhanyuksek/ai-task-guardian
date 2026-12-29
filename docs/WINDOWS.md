# Try Guardian on Windows

Open PowerShell in the extracted repository folder. Use Python 3.11 or
newer. If your Python launcher is `py`, substitute `py -3` for `python`.

## Run the demo

```powershell
python --version
python -X utf8 guardian.py demo
```

The demo uses a simulated weekly quota. It needs no account, pip install,
Git, Bash or WSL. If your terminal cannot refresh in place, the demo
prints all five snapshots.

## Try a real project

Install and sign in to your agent CLI first. Check that PowerShell can
find it with `Get-Command codex`, `Get-Command claude` or `Get-Command agy`.
Choose a trusted project and replace the example path below.

```powershell
$project = "C:\Projects\My App"
python -X utf8 guardian.py start $project --agent codex --dry-run
python -X utf8 guardian.py start $project --agent codex
```

Replace `codex` with `claude` or `antigravity` for another client. Omit
`--agent codex` to configure all detected clients. Review permissions in the
client, open a new chat in that project and send a request. Keep the
Guardian folder and Python installation in place.

```powershell
python -X utf8 guardian.py doctor codex --project $project
python -X utf8 guardian.py monitor --project $project --watch
```

Press Ctrl+C to exit the monitor. If it shows one reading and exits, try
Windows Terminal. For the optional dashboard, use
`python -X utf8 guardian.py open --project $project`.

To remove the project's Guardian hooks, run

```powershell
python -X utf8 guardian.py uninstall --project $project
```

## Scope of the preview

Native Windows client hooks still need live validation. A successful setup
check does not prove a hook ran. Look for a new reading after your prompt.
Claude Code needs a version that supports direct hook arguments. If the
Python executable path contains spaces, its status line also needs
`python` on the client's PATH. See [Claude Code hooks](https://code.claude.com/docs/en/hooks)
and [status line setup](https://code.claude.com/docs/en/statusline).

Protected Git copies and the optional MCP stack are outside this preview.
For the Linux workflow under WSL, use the Bash launcher and run your agent,
Python and Guardian in the same Linux environment.
