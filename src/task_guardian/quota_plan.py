"""Offline, dependency-aware planning in percentage points of each visible window."""
import argparse
from graphlib import TopologicalSorter
import json
from pathlib import Path
import re
import subprocess
import time


if __package__:
    from .cost_history import History
else:
    from cost_history import History


def capacity(current, previous):
    """Leave a verification margin in every window, never sum different windows."""
    return {key: max(0, value - max(5, 2 * max(0, previous.get(key, value) - value)))
            for key, value in current.items()}


def select(steps, current, previous=None, *, history=None, allow_limited=False):
    """Include required work and its prerequisites first, then optional bundles in order."""
    if not isinstance(steps, list) or not steps:
        raise ValueError("Expected a non-empty steps array")
    if not isinstance(current, dict) or any(
        type(v) not in (int, float) or not 0 <= v <= 100 for v in current.values()
    ):
        raise ValueError("Remaining quota must be an object of percentages")
    graph, tasks = {}, {}
    for task in steps:
        key = task.get("step_id") if isinstance(task, dict) else None
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,48}", key) or key in tasks:
            raise ValueError("Expected unique, short step IDs")
        group = task.get("cost_group")
        if group is not None and (not isinstance(group, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", group)):
            raise ValueError(f"Invalid cost_group for {key}")
        deps = task.get("dependencies", [])
        if not isinstance(deps, list) or not all(isinstance(dep, str) for dep in deps):
            raise ValueError(f"Invalid dependencies for {key}")
        for flag in ("optional", "deliverable"):
            if type(task.get(flag, False)) is not bool:
                raise ValueError(f"Invalid {flag} flag for {key}")
        if task.get("status", "pending") not in ("pending", "in_progress", "completed"):
            raise ValueError(f"Unresolved status for {key}")
        graph[key] = deps
        tasks[key] = task
    order = list(TopologicalSorter(graph).static_order())
    if set(order) != set(tasks):
        raise ValueError("Unknown prerequisite")
    done = {k for k in tasks if tasks[k].get("status") == "completed"}
    active = [k for k in tasks if tasks[k].get("status") == "in_progress"]
    if len(active) > 1 or any(set(graph[k]) - done for k in done.union(active)):
        raise ValueError("Inconsistent progress or unfinished prerequisites")
    pending = [k for k in tasks if k not in done]
    available = capacity(current, previous or {})
    selected = []
    learned = history.estimates(steps, current) if history else {}

    missing = [k for k in pending if tasks[k].get("quota_cost") is None and k not in learned]

    def result(mode):
        return {"mode": mode, "selected": selected,
                "deferred": [k for k in pending if k not in selected],
                "capacity": available, "learned": learned, "missing_costs": missing}

    if not pending:
        return result("complete")
    if not current:
        return result("unknown")
    if min(current.values()) <= 5:
        return result("close")
    limited = min(available.values()) <= 10
    if limited and not allow_limited:
        selected.extend(active)
        return result("finish")
    if limited:
        # Keep the ordinary reserve AND stress the whole bundle at triple
        # its estimate plus one point for measurement error in every window.
        available = {w: min(left, (current[w] - 1) / 3) for w, left in available.items()}

    def bundle(keys):
        needed = set(keys)
        for k in reversed(order):
            if k in needed:
                needed.update(graph[k])
        return [k for k in order if k in needed and k not in done and k not in selected]

    left = available.copy()

    def include(keys):
        group = bundle(keys)
        costs = dict.fromkeys(left, 0)
        for k in group:
            estimate = tasks[k].get("quota_cost")
            prediction = learned.get(k, {}).get("points", {})
            if estimate is None:
                estimate = prediction
            if not isinstance(estimate, dict):
                return False
            if "*" not in estimate and set(estimate) != set(left):
                return False
            for window in left:
                value = estimate.get(window, estimate.get("*"))
                if type(value) not in (int, float) or not 0 < value <= 100:
                    return False
                costs[window] += max(value, prediction.get(window, 0))
        if any(costs[w] > left[w] for w in left):
            return False
        for w in left:
            left[w] -= costs[w]
        selected.extend(group)
        return True

    if limited:
        for key in pending:
            if tasks[key].get("optional") or not tasks[key].get("deliverable"):
                continue
            group = bundle([key])
            if active and active[0] not in group:
                continue
            if include([key]):
                if active:
                    selected.remove(active[0])
                    selected.insert(0, active[0])
                return result("limited")
        selected.extend(active)
        return result("finish")

    if active and not include(active):
        selected.extend(active)
        return result("finish")
    required = [k for k in pending if not tasks[k].get("optional")]
    if not include(required):
        # Only explicitly usable outcomes can justify starting a partial plan.
        # Charge every unfinished prerequisite before accepting a milestone.
        if active:
            # Re-evaluate the entire bundle including the active prerequisite.
            selected.clear()
            left.update(available)
        for key in required:
            if not tasks[key].get("deliverable") or key in selected:
                continue
            if active and active[0] not in bundle([key]):
                continue
            if include([key]) and active:
                selected.remove(active[0])
                selected.insert(0, active[0])
                break
        if active and not selected:
            selected.extend(active)
            return result("finish")
        return result("partial" if selected else "blocked")
    for key in pending:
        if key not in selected:
            include([key])
    if not selected:
        return result("blocked")
    return result("full" if len(selected) == len(pending) else "core")


def project_plan(root, steps, current, previous=None, *, history=None, allow_limited=False):
    """Limit protected plans to the next acceptance check and its prerequisites."""
    if __package__:
        from .protected import accepted_milestones, milestone_names
    else:
        from protected import accepted_milestones, milestone_names

    names = milestone_names(root)
    if not names:
        return select(steps, current, previous, history=history, allow_limited=allow_limited)
    # Validate the entire graph before limiting the scope.
    select(steps, {})
    tasks = {s["step_id"]: s for s in steps}
    passed = accepted_milestones(root, names)

    def pause(name, reason):
        return {"mode": "verification", "milestone": name, "reason": reason,
                "verified": passed, "selected": [], "deferred": list(tasks),
                "capacity": capacity(current, previous or {}), "learned": {}, "missing_costs": []}

    for name in names:
        if name not in tasks:
            return pause(name, "missing")
        if tasks[name].get("status") == "completed" and name not in passed:
            return pause(name, "unverified")

    target = next((name for name in names if tasks[name].get("status") != "completed"), None)
    if not target:
        return dict(select(steps, current, previous, history=history, allow_limited=allow_limited), verified=passed)
    if target in passed:
        return pause(target, "sync")
    required = set()
    stack = [target]
    while stack:
        key = stack.pop()
        if key not in required:
            required.add(key)
            stack.extend(tasks[key].get("dependencies", []))
    later = names[names.index(target) + 1:]
    if required.intersection(later) or any(
        s.get("status") == "in_progress" and s["step_id"] not in required for s in steps
    ):
        return pause(target, "order")
    # Do not treat a helper as a smaller deliverable than the tested outcome.
    scope = [dict(s, optional=False, deliverable=s["step_id"] == target)
             for s in steps if s["step_id"] in required]
    result = select(scope, current, previous, history=history, allow_limited=allow_limited)
    waiting = [s["step_id"] for s in steps if s["step_id"] not in required
               and s.get("status") != "completed"]
    result["deferred"].extend(waiting)
    if waiting and result["mode"] == "full":
        result["mode"] = "partial"
    return dict(result, milestone=target, verified=passed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--remaining", help="JSON object with remaining percentages")
    source.add_argument("--agent", choices=["codex", "antigravity"], help="Read live CLI quota")
    parser.add_argument("--history-agent", choices=["codex", "claude", "antigravity"],
                        help="Use this agent's local history for an offline preview")
    parser.add_argument("--project", type=Path, default=Path.cwd(), help="Project whose history to read")
    parser.add_argument("--limited", action="store_true", help="Preview experimental low-quota selection")
    args = parser.parse_args()
    if args.agent and args.history_agent:
        parser.error("--history-agent is for offline previews only")
    try:
        data = json.loads(args.plan.read_text(encoding="utf-8-sig"))
        if args.agent:
            if __package__:
                from .subscriptions import read_live, windows
            else:
                from subscriptions import read_live, windows
            current = windows(args.agent, read_live(args.agent), time.time())
            if not current:
                parser.error("No live quota available. Check the signed-in CLI.")
        else:
            current = json.loads(args.remaining)
        agent = args.agent or args.history_agent
        history = History(args.project, agent) if agent else None
        print(json.dumps(project_plan(args.project.resolve(), data["steps"], current, history=history, allow_limited=args.limited), indent=2))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
