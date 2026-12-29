"""Read local Guardian observations without contacting the agent or provider."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import shutil
import textwrap
import sys
import time
import unicodedata

from .subscriptions import CACHE_SECONDS, strategy, project_key, session_plan, plan_signature
from .cost_history import History, group_key
from .local_io import live_terminal


def sessions(root, directory, now, *, audit=False):
    plans = root / ".guardian" / "plans"
    manual = root / ".guardian" / "subscription-plan.json"
    key = project_key(root)
    found = []
    for path in directory.glob("*"):
        if not re.fullmatch("[a-f0-9]{64}", path.name):
            continue
        try:
            state = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(state, dict):
                continue
            plan = plans / (path.name[:20] + ".json")
            if state.get("project") != key and ("project" in state or not plan.is_file()):
                continue
            agent = state.get("agent", "unknown")
            at = state.get("at", 0)
            age = now - at
            values = state.get("values", {})
            if not isinstance(values, dict) or not all(type(v) in (float, int) and 0 <= v <= 100
                                                       for v in values.values()):
                continue
            stale = not 0 <= age < (120 if agent == "claude" else CACHE_SECONDS)
            previous = state.get("previous", {})
            mode = strategy(values, previous)[0]
        except (OSError, TypeError, ValueError, AttributeError):
            continue
        row = dict(session=path.name[:8], agent=agent, at=at, stale=stale,
                   values=values, minutes=state.get("minutes", {}), mode=mode, plan="waiting" if state.get("planning_intro") else "none",
                   tasks=[], deferred=[], last=state.get("last_success"),
                   samples=state.get("samples", []), guidance=state.get("last_guidance"),
                   resets=state.get("resets", {}))
        if audit:
            row["epoch"] = state.get("epoch")
            counts = state.get("guidance_counts")
            row["counts"] = counts if counts and counts.get("project") == key else None
        if manual.is_file():
            plan = manual
        if plan.is_file():
            try:
                row["plan_at"] = plan.stat().st_mtime
                steps = json.loads(plan.read_text(encoding="utf-8-sig"))["steps"]
                history = History(root, agent, directory) if agent != "unknown" else None
                result = session_plan(root, steps, values, previous, state, history)
                if (plan != manual and result["mode"] == "complete"
                        and state.get("retired_plan") == plan_signature(steps)):
                    row["plan"] = "previous"
                    row["previous_count"] = len(steps)
                    found.append(row)
                    continue
                if audit:
                    row["step_audit"] = step_audit(root, steps, state, result)
                if result["mode"] in ("limited", "refresh"):
                    row["mode"] = result["mode"]
                if "verified" in result:
                    row.update(verified=result["verified"], milestone=result.get("milestone"),
                               reason=result.get("reason"))
                row.update(plan=result["mode"], deferred=result["deferred"] if values and not stale else [],
                           tasks=[(s["step_id"], s.get("status", "pending")) for s in steps])
            except (ValueError, TypeError, KeyError, OSError):
                row["plan"] = "invalid"
        found.append(row)
    return sorted(found, key=lambda row: row["at"], reverse=True)


def observed_drops(samples):
    """Sum adjacent short, monotonic intervals only. Never bridge missing readings."""
    totals = {}
    intervals = 0
    for (start, before), (end, after) in zip(samples, samples[1:]):
        if not 0 < end - start < 300 or not before or before.keys() != after.keys():
            continue
        if not all(0 <= after[k] <= before[k] <= 100 for k in before):
            continue
        intervals += 1
        for key in before:
            totals[key] = totals.get(key, 0) + before[key] - after[key]
    return totals, intervals


def step_audit(root, steps, state, result):
    """Compare the current estimate with shared readings, without assigning cost."""
    task = next((s for s in steps if s.get("status") == "in_progress"), None)
    if not task:
        return []
    name = task["step_id"]
    lines = [f"  In progress: {name}"]
    observation = state.get("observing") or {}
    start = observation.get("reading") or {}
    before, after = start.get("values"), state.get("values")
    if (observation.get("id") != name or observation.get("group") != group_key(root, task)
            or start.get("epoch") is None or start["epoch"] != state.get("epoch")
            or not before or not after or before.keys() != after.keys()
            or start["at"] >= state["at"] or any(after[k] > before[k] for k in after)):
        return lines + ["  No comparable readings for this step yet."]
    lines.append(f"  Account change since {datetime.fromtimestamp(start['at']):%H:%M:%S}"
                 " (all chats, not task cost)")
    estimate = task.get("quota_cost") or {}
    learned = result["learned"].get(name, {}).get("points", {})
    for key in after:
        label = {300: "5 hours", 10080: "weekly"}.get(state.get("minutes", {}).get(key), key)
        drop = before[key] - after[key]
        value = estimate.get(key, estimate.get("*")) if isinstance(estimate, dict) else None
        if value is None:
            value = learned.get(key)
        if type(value) in (float, int) and 0 < value <= 100:
            limit = max(value, learned.get(key, 0))
            note = "  ·  above estimate" if drop > limit else ""
            plan = f"{limit:g} pp{note}"
        else:
            plan = "unknown"
        lines.append(f"    {clean(label)}  {drop:g} pp drop  ·  step estimate {plan}")
    return lines


def audit_lines(row):
    samples = row["samples"]
    try:
        # Do not combine older usage windows or sessions split by long gaps.
        if row.get("epoch") is not None:
            samples = [pair for pair in samples if pair[0] >= row["epoch"]]
        drops, valid = observed_drops(samples)
        summary = ", ".join(f"{ascii(k)} {v:g} pp" for k, v in drops.items())
        intervals = max(0, len(samples) - 1)
        lines = [f"  Shared account drop ({valid}/{intervals} intervals): {summary or 'unknown'}"]
    except (ValueError, TypeError, KeyError, AttributeError):
        lines = ["  Shared account drop: invalid samples"]
    lines.extend(row.get("step_audit", []))
    counts = row["counts"]
    if counts:
        since = datetime.fromtimestamp(counts["since"])
        lines.append(f"  Hook context since {since:%Y-%m-%d %H:%M:%S}: "
                     f"{counts['messages']} messages, {counts['bytes']} UTF-8 bytes")
    elif row["guidance"]:
        size = len(row["guidance"]["message"].encode("utf-8"))
        lines.append(f"  Hook context: last message only ({size} UTF-8 bytes), total unknown")
    else:
        lines.append("  Hook context: none recorded")
    return lines


def age_label(seconds):
    if seconds < 0:
        return "clock mismatch"
    if seconds < 60:
        return f"{int(seconds)}s ago"
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    return f"{int(seconds // 3600)}h {int(seconds % 3600 // 60)}m ago"


def clean(value):
    return "".join(c for c in str(value) if c.isprintable())


def display(root, directory, now, *, audit=False, session=None):
    rows = sessions(root, directory, now, audit=audit)
    protected = (root / ".git/guardian/settings.json").is_file()
    width = min(76, max(40, shutil.get_terminal_size().columns - 2))
    lines = [f"GUARDIAN  /  {clean(root.name)}    {datetime.fromtimestamp(now):%H:%M:%S}",
             f"Local records   ·   Protection {'on' if protected else 'off'}"]
    if session:
        rows = [row for row in rows if row["session"] == session]
    if not rows:
        lines.append("No matching hook observation. Check guardian doctor, project and session.")
    # Show the newest reading per agent and keep concurrent recent sessions visible.
    older = []
    seen = set()
    for row in rows:
        agent = clean(row["agent"])
        if not audit and not session and agent in seen and row["stale"]:
            older.append(row)
            continue
        seen.add(agent)
        label = "STALE" if row["stale"] else "recent"
        if not row["values"]:
            label = "unavailable"
        age = age_label(now - row["at"])
        lines += ["", "─" * width, f"{agent}  {row['session']}   ·   {label}   ·   {age}"]
        values = row["values"]
        if not values and row["last"]:
            values = row["last"]["values"]
            lines.append(f"  Last successful reading ({age_label(now - row['last']['at'])})")
        for key, value in values.items():
            name = {300: "5 hours", 10080: "weekly"}.get(row["minutes"].get(key), key)
            reset = row["resets"].get(key)
            suffix = ""
            if type(reset) in (int, float) and 0 < reset - now < 366 * 86400:
                suffix = f"   resets {datetime.fromtimestamp(reset):%d %b %H:%M}"
            elif reset and type(reset) in (int, float) and reset <= now:
                suffix = "   reset passed"
            n = 18 if width >= 60 else 10
            filled = int(n * value / 100)
            bar = "█" * filled + "░" * (n - filled)
            meter = f"  {clean(name)[:24]:9} {bar}  {value:5.1f}%"
            lines.append(meter + ("\n " if len(meter + suffix) > width else "") + suffix)
        lines.append(f"  Quota: {row['mode']}   ·   Plan: {row['plan']}")
        guidance = row["guidance"]
        if guidance and not audit:
            when = datetime.fromtimestamp(guidance["at"])
            message = clean(guidance["message"])
            if message.startswith("Guardian: only for multi-step"):
                _, separator, advice = message.partition("Guardian [")
                message = "Plan requested for multi-step work."
                if separator:
                    message += " [" + advice
            lines.append(f"  Last guidance  {when:%H:%M:%S}")
            lines.extend(textwrap.wrap(message, width=width, initial_indent="    ",
                                       subsequent_indent="    ", max_lines=3, placeholder="…"))
        if row["plan"] == "previous":
            when = datetime.fromtimestamp(row["plan_at"])
            lines.append(f"  Previous plan  {when:%d %b %H:%M}   ·   {row['previous_count']} completed")
            lines.append("  No plan for the latest request yet.")
        if row["tasks"]:
            done = sum(status == "completed" for _, status in row["tasks"])
            when = datetime.fromtimestamp(row["plan_at"])
            lines.append(f"  Saved plan  {when:%d %b %H:%M}   ·   {done}/{len(row['tasks'])} reported")
            if row["plan"] == "complete":
                lines.append("  Saved plan finished. Current request status unknown.")
                if not session and not audit:
                    lines.append(f"  View steps with --session {row['session']}")
        if "verified" in row:
            lines.append("  Accepted at HEAD: " + (", ".join(row["verified"]) or "none"))
            if row["milestone"]:
                lines.append(f"  Milestone: {row['milestone']}  |  {row['reason'] or 'target'}")
        if audit:
            lines.extend(audit_lines(row))
            continue
        if not session and row["plan"] == "complete":
            continue
        for step, status in row["tasks"]:
            if status == "pending" and step in row["deferred"]:
                status = "deferred"
            icon = {"completed": "✓", "in_progress": "›", "pending": "○", "deferred": "–"}[status]
            lines.append(f"  {icon} {step}   {status}")
    if older:
        lines += ["", "Earlier readings  ·  use --session ID"]
        for row in older:
            lines.append(f"  {row['session']}   {clean(row['agent'])}   {age_label(now - row['at'])}   {row['plan']}")
    lines += ["", "Shared quota includes other chats. Task status is agent-reported."]
    if audit:
        lines += ["pp = percentage points in the latest reading period, excluding gaps >= 5 min,",
                  "missing windows and visible resets. Sessions may overlap. Do not sum them.",
                  "Bytes measure hook text only. Guardian quota cost and savings are unknown."]
    return "\n".join(lines)


def fit_line(line, columns):
    # Leave the rightmost cell unused to avoid auto-wrap on the bottom row.
    space = max(0, columns - 1)
    result = []
    for char in line:
        if not char.isprintable():
            continue
        width = 0 if unicodedata.combining(char) else (
            2 if unicodedata.east_asian_width(char) in ("W", "F") else 1)
        if width > space:
            break
        result.append(char)
        space -= width
    return "".join(result)


def watch_frame(snapshot, columns, rows):
    lines = snapshot.splitlines()
    if len(lines) >= rows:
        lines = [line for line in lines if line and not line.startswith("─")]
    available = max(1, rows - 1)
    hidden = max(0, len(lines) - available)
    lines = lines[:available]
    if rows > 1:
        hint = f"  ·  +{hidden} lines, omit --watch for all" if hidden else ""
        lines.append("Ctrl+C exit  ·  5s" + hint)
    # Absolute cursor positioning avoids scrollback even on the last line.
    return "".join(f"\033[{i};1H\033[2K" + fit_line(line, columns)
                   for i, line in enumerate(lines, 1)) + "\033[J"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--watch", action="store_true", help="Refresh local files every 5 seconds")
    parser.add_argument("--audit", action="store_true", help="Show quota intervals and emitted context")
    parser.add_argument("--session", help="Focus on one eight-character monitor ID")
    args = parser.parse_args(argv)
    root = args.project.resolve()
    if not root.is_dir():
        parser.error("Choose an existing project directory")
    live = args.watch and live_terminal()
    if args.watch and not live:
        print("Live view requires an interactive terminal. Showing one snapshot.", file=sys.stderr)
    try:
        if live:
            sys.stdout.write("\033[?1049h\033[?25l")
        while True:
            snapshot = display(root, Path.home() / ".guardian/subscriptions", time.time(),
                               audit=args.audit, session=args.session)
            if not live:
                print(snapshot)
                return
            columns, rows = shutil.get_terminal_size()
            sys.stdout.write(watch_frame(snapshot, columns, rows))
            sys.stdout.flush()
            time.sleep(5)
    except KeyboardInterrupt:
        return
    finally:
        if live:
            sys.stdout.write("\033[?25h\033[?1049l")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
