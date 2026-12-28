"""Replay a synthetic quota decline with no agent, account or network."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from task_guardian.quota_plan import select


def replay():
    steps = json.loads(Path(__file__).with_name("subscription_plan.json").read_text())["steps"]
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


if __name__ == "__main__":
    print("Offline simulation | Same backlog, decreasing quota")
    print("Weekly  Mode     Selected                     Deferred")
    for weekly, plan in replay():
        chosen = ", ".join(plan["selected"]) or "-"
        deferred = ", ".join(plan["deferred"]) or "-"
        print(f"{weekly:>5}%  {plan['mode']:<8} {chosen:<28} {deferred}")
