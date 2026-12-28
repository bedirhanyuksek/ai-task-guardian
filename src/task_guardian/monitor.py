"""Read local Guardian observations without contacting the agent or provider."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import sys
import time

from .subscriptions import CACHE_SECONDS, strategy, project_key, session_plan
from .cost_history import History


def sessions(root, directory, now, *, audit=False):
    plans = root / ".guardian" / "plans"
    manual = root / ".guardian" / "subscription-plan.json"
    key = project_key(root)
    found = []
    for path in directory.glob("*"):
        if not re.fullmatch("[a-f0-9]{64}", path.name):
            continue
        try:
            state = json.loads(path.read_text())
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
            counts = state.get("guidance_counts")
            row["counts"] = counts if counts and counts.get("project") == key else None
        if manual.is_file():
            plan = manual
        if plan.is_file():
            try:
                steps = json.loads(plan.read_text())["steps"]
                history = History(root, agent, directory) if agent != "unknown" else None
                result = session_plan(root, steps, values, previous, state, history)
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


def audit_lines(row):
    samples = row["samples"]
    try:
        drops, valid = observed_drops(samples)
        summary = ", ".join(f"{ascii(k)} {v:g} pp" for k, v in drops.items())
        intervals = max(0, len(samples) - 1)
        lines = [f"  Shared account drop ({valid}/{intervals} intervals): {summary or 'unknown'}"]
    except (ValueError, TypeError, KeyError, AttributeError):
        lines = ["  Shared account drop: invalid samples"]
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


def display(root, directory, now, *, audit=False):
    rows = sessions(root, directory, now, audit=audit)
    protected = (root / ".git/guardian/settings.json").is_file()
    lines = [f"GUARDIAN   {root.name}    {datetime.fromtimestamp(now):%H:%M:%S}",
             f"Local snapshots  |  Protected setup: {'yes' if protected else 'no'}"]
    if not rows:
        lines.append("No matching hook observation yet. Check guardian doctor and the project path.")
    for row in rows:
        age = int(now - row["at"])
        label = "STALE" if row["stale"] else "recent"
        if not row["values"]:
            label = "unavailable"
        lines += ["", f"{row['agent']}  {row['session']}   {label}  ({age}s ago)"]
        values = row["values"]
        if not values and row["last"]:
            values = row["last"]["values"]
            lines.append(f"  Last successful reading ({int(now - row['last']['at'])}s ago)")
        for key, value in values.items():
            key = {300: "5 hours", 10080: "weekly"}.get(row["minutes"].get(key), key)
            key = "".join(c for c in key if c.isprintable())[:48]
            filled = int(value / 5)
            lines.append(f"  {key:14} [{'#'*filled}{'.'*(20-filled)}] {value:5.1f}% left")
        done = sum(status == "completed" for _, status in row["tasks"])
        lines.append(f"  Quota mode: {row['mode']}  |  Plan: {row['plan']}  |  "
                     f"Reported done: {done}/{len(row['tasks'])}")
        if "verified" in row:
            lines.append("  Accepted at HEAD: " + (", ".join(row["verified"]) or "none"))
            if row["milestone"]:
                lines.append(f"  Milestone: {row['milestone']}  |  {row['reason'] or 'target'}")
        if audit:
            lines.extend(audit_lines(row))
            continue
        for step, status in row["tasks"]:
            if status == "pending" and step in row["deferred"]:
                status = "deferred"
            lines.append(f"  {status:14} {step}")
    lines += ["", "Shared quota includes other chats. Task status is agent-reported."]
    if audit:
        lines += ["pp = percentage points across retained readings, excluding gaps >= 5 min,",
                  "missing windows and visible resets. Sessions may overlap. Do not sum them.",
                  "Bytes measure hook text only. Guardian quota cost and savings are unknown."]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--watch", action="store_true", help="Refresh local files every 5 seconds")
    parser.add_argument("--audit", action="store_true", help="Show quota intervals and emitted context")
    args = parser.parse_args(argv)
    root = args.project.resolve()
    if not root.is_dir():
        parser.error("Choose an existing project directory")
    try:
        while True:
            if args.watch and sys.stdout.isatty():
                print("\033[2J\033[H", end="")
            print(display(root, Path.home() / ".guardian/subscriptions", time.time(), audit=args.audit), flush=True)
            if not args.watch:
                break
            time.sleep(5)
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()
