"""Replay a synthetic quota decline with no agent, account or network."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from task_guardian.quota_plan import select


def tasks():
    return json.loads(Path(__file__).with_name("subscription_plan.json").read_text())["steps"]


def replay():
    steps = tasks()
    for step in steps:
        if step["step_id"] == "list":
            step["deliverable"] = True
        if step["step_id"] == "search":
            step["optional"] = False
    previous = {}
    for weekly in (50, 40, 31, 22, 5):
        current = {"primary": 80, "secondary": weekly}
        plan = select(steps, current, previous)
        yield weekly, plan
        previous = current


ACTIONS = {
    "full": "All four tasks fit the estimate.",
    "core": "Keep search. Leave CSV export for later.",
    "partial": "Keep a usable list. Defer search and export.",
    "finish": "Quota fell fast. Finish any work in progress.",
    "close": "Start no new edits. Verify and report gaps.",
}


def frame(weekly, plan, color=False):
    def paint(text, code):
        return f"\033[{code}m{text}\033[0m" if color else text

    mode = plan["mode"]
    accent = {"full": "32", "core": "36", "partial": "33", "finish": "33", "close": "31"}[mode]
    filled = round(weekly / 5)
    meter = paint("█" * filled, accent) + paint("░" * (20 - filled), "90")
    lines = [
        paint("GUARDIAN", "1") + "  /  Task list" + paint("                 Offline simulation", "90"),
        paint("─" * 57, "90"),
        f"Weekly quota   {meter}  " + paint(f"{weekly:>3}% left", accent),
        "",
    ]
    for task in tasks():
        selected = task["step_id"] in plan["selected"]
        icon = paint("›", accent) if selected else paint("·", "90")
        state = paint("Selected", accent) if selected else paint("Deferred", "90")
        lines.append(f"  {icon}  {task['title']:<40}{state}")
    lines.extend(["", paint(f"{mode.upper():<10}", accent) + ACTIONS[mode]])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watch", action="store_true", help="Play the five decisions in place")
    args = parser.parse_args()
    if args.watch:
        live = sys.stdout.isatty() and os.environ.get("TERM") != "dumb"
        try:
            previous_height = 0
            for weekly, plan in replay():
                text = frame(weekly, plan, live)
                if live and previous_height:
                    time.sleep(2.6)
                    columns, rows = shutil.get_terminal_size()
                    if columns > 57 and rows > previous_height:
                        print(f"\033[{previous_height}A\033[J", end="")
                print(text, flush=True)
                previous_height = text.count("\n") + 1
        except KeyboardInterrupt:
            return
        return
    print("Offline simulation | Same backlog, decreasing quota")
    print("Weekly  Mode     Selected                     Deferred")
    for weekly, plan in replay():
        chosen = ", ".join(plan["selected"]) or "-"
        deferred = ", ".join(plan["deferred"]) or "-"
        print(f"{weekly:>5}%  {plan['mode']:<8} {chosen:<28} {deferred}")


if __name__ == "__main__":
    main()
