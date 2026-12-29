# Follow a project

From the Guardian checkout, run

```bash
./guardian monitor --project /path/to/app --watch
```

The terminal refreshes in place every five seconds. Press Ctrl+C to return
to the previous screen. Omit `--watch` for a full snapshot. Redirected output
and terminals with `TERM=dumb` show one snapshot.

The newest reading for each agent and other recent sessions appear first.
Add `--session ID` with the eight-character ID to follow a single chat.

## Reading the output

- **STALE** means no recent quota reading. An idle chat, a long tool run
  and a stopped session can all look the same.
- **Plan** shows what fits the last reading. The agent reports progress.
  Check the saved plan time before assuming it belongs to the current task.
- **Last guidance** shows what Guardian asked the agent to do. Use
  [protected mode](PROTECTED.md) for independent checks on committed work.

## Inspect usage

```bash
./guardian monitor --project /path/to/app --audit
```

Audit compares the active step's estimate with the change in shared account
quota since its first observed reading. Cached readings can predate a step.
Other chats can contribute to the drop. Never sum overlapping sessions.

Drops are measured in percentage points within the latest continuous period.
Guardian skips missing windows, visible increases and gaps of five minutes
or more. One reading is insufficient to measure consumption.

The hook counter measures messages and UTF-8 bytes since the displayed time.
It excludes status lines, model replies, plan edits and repeated context
processing. Its time range can differ from the quota samples. You cannot
convert this byte count into subscription cost.

## Optional local dashboard

Run `./guardian open` to browse registered projects in a Turkish web interface.
Add `--project /path/to/app` for one project. Use `./guardian dashboard` to
serve without opening a browser or `--port 0` to pick an available port.
Press Ctrl+C in the server terminal to stop it.

The monitor and dashboard read local records without querying a provider.
The hook keeps up to 240 readings and the latest guidance per session.
The project list comes from `~/.guardian/projects/`. Uninstalling removes
the relevant registration. Other local processes can read the dashboard
while it runs.
