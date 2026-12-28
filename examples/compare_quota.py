"""Offline sensitivity analysis. No model, account reads or measured token costs."""
import argparse
from itertools import permutations, product
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from task_guardian.quota_plan import select

POLICIES = ("initial", "live", "guardian", "limited", "trial", "buffered")
# Each task delivers one independent, equally weighted result, including its test.
TASKS = (("small", 4, 2), ("medium", 8, 4), ("large", 12, 6))


def scenarios(stress=False, extreme=False):
    if extreme:
        return product(permutations(TASKS), (7, 11, 14, 19, 30), (8, 14, 55),
                       (1.1, 1.8, 3.5, 4), (0, 9))
    if stress:
        return product(permutations(TASKS), (10, 17, 27, 43), (9, 25),
                       (1.25, 1.75, 2.25), (0, 7))
    return product(permutations(TASKS), (8, 12, 16, 24, 36, 50), (12, 70),
                   (0.75, 1, 1.5, 2, 3), (0, 10))


def replay(policy, order, primary, weekly, factor, peer, overhead=0):
    pending = [{"step_id": name, "deliverable": True,
                "quota_cost": {"primary": p, "secondary": w}} for name, p, w in order]
    current = {"primary": primary, "secondary": weekly}
    initial = current.copy()
    previous = {}
    unexpected = dict.fromkeys(current, 0)
    completed = []
    interrupted = None
    spent = dict.fromkeys(current, 0)
    while pending:
        if policy in ("guardian", "limited"):
            plan = select(pending, current, previous, allow_limited=policy == "limited")
            if not plan["selected"]:
                break
            step = next(s for s in pending if s["step_id"] == plan["selected"][0])
        else:
            visible = initial if policy == "initial" else current
            reserve = {k: max(5, 2 * unexpected[k]) if policy in ("trial", "buffered") else 5
                       for k in current}
            def fits(task):
                for window, estimate in task["quota_cost"].items():
                    margin = reserve[window]
                    if policy == "buffered":
                        margin = max(margin, estimate + 1)
                    if estimate + margin > visible[window]:
                        return False
                return True

            step = next((s for s in pending if fits(s)), None)
            if not step:
                break
        # The decision sees estimates only. Costs and the peer shock are revealed later.
        previous = current.copy()
        estimate = step["quota_cost"]
        cost = {k: factor * estimate[k] + overhead for k in current}
        fraction = min(1, *(current[k] / cost[k] for k in current))
        for k in current:
            initial[k] -= estimate[k]
            spent[k] += cost[k] * fraction
            current[k] = 0 if current[k] / cost[k] == fraction else current[k] - cost[k] * fraction
        if fraction < 1:
            interrupted = step["step_id"]
            break
        completed.append(step["step_id"])
        pending.remove(step)
        if len(completed) == 1:
            current["primary"] = max(0, current["primary"] - peer)
        unexpected = {k: previous[k] - current[k] - estimate[k] for k in current}
        if min(current.values()) <= 0:
            break
    return {"completed": completed, "interrupted": interrupted, "spent": spent,
            "remaining": current}


def compare(extra=0, stress=False, extreme=False):
    groups = {}
    for case in scenarios(stress, extreme):
        group = "peer" if case[-1] else "solo"
        for policy in POLICIES:
            result = replay(policy, *case, overhead=extra if policy in ("guardian", "limited", "trial", "buffered") else 0)
            for scope in (group, "all"):
                stats = groups.setdefault(scope, {}).setdefault(policy, dict(
                    runs=0, full=0, completed=0, exhausted=0, interrupted=0, idle=0, primary=0, secondary=0))
                stats["runs"] += 1
                stats["full"] += int(len(result["completed"]) == len(TASKS))
                stats["exhausted"] += int(min(result["remaining"].values()) <= 0)
                stats["completed"] += len(result["completed"])
                stats["interrupted"] += int(result["interrupted"] is not None)
                stats["idle"] += int(not result["completed"] and not result["interrupted"])
                for k, value in result["spent"].items():
                    stats[k] += value
    return groups


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    grids = parser.add_mutually_exclusive_group()
    grids.add_argument("--extreme", action="store_true", help="Test up to fourfold cost errors")
    grids.add_argument("--stress", action="store_true", help="Use different budgets and cost errors")
    args = parser.parse_args()
    reports = {str(extra): compare(extra, args.stress, args.extreme) for extra in (0, 0.25)}
    if args.json:
        print(json.dumps(reports))
    else:
        print("Synthetic scenarios only | Totals per policy | No subscription measurements")
        for extra, groups in reports.items():
            print(f"Assumed extra points per Guardian or experimental task in each window: {extra}")
            print("Group  Policy      Runs  Done  Full  Interrupted  Empty  Idle  Primary  Weekly")
            for scope, policies in groups.items():
                for name, s in policies.items():
                    print(f"{scope:<7}{name:<12}{s['runs']:4}{s['completed']:6}"
                          f"{s['full']:6}{s['interrupted']:13}{s['exhausted']:7}{s['idle']:6}{s['primary']:9.1f}{s['secondary']:8.1f}")
