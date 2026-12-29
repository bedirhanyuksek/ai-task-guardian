"""Local subscription hooks. No model calls or API keys. See docs/SUBSCRIPTIONS.md."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from threading import Timer

if __package__:
    from .local_io import exclusive_lock
    from .cost_history import History, group_key
    from .quota_plan import capacity, project_plan
    from .protected import milestone_names
else:
    from local_io import exclusive_lock
    from cost_history import History, group_key
    from quota_plan import capacity, project_plan
    from protected import milestone_names

AGENTS = ("codex", "claude", "antigravity")
CACHE_SECONDS = 30


def codex_usage():
    return codex_read("account/rateLimits/read")


def codex_read(method, params=None):
    requests = [
        {"id": 1, "method": "initialize", "params": {
            "clientInfo": {"name": "task_guardian", "version": "0.1.0"}}},
        {"method": "initialized"},
        {"id": 2, "method": method, **({"params": params} if params is not None else {})},
    ]
    with subprocess.Popen([shutil.which("codex") or "codex", "app-server"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8") as proc:
        timer = Timer(8, proc.kill)
        timer.start()
        try:
            def send(request):
                print(json.dumps(request), file=proc.stdin, flush=True)

            send(requests[0])
            for line in proc.stdout:
                reply = json.loads(line)
                if reply.get("id") == 1:
                    if "error" in reply:
                        break
                    send(requests[1])
                    send(requests[2])
                elif reply.get("id") == 2:
                    return reply.get("result") or {}
        finally:
            timer.cancel()
            proc.stdin.close()
            try:
                proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                proc.kill()
    return {}


def percent(value, scale=100):
    if type(value) in (int, float) and 0 <= value <= scale:
        return 100 * value / scale
    return None


def windows(agent, data, now):
    """Keep independent windows separate. Never convert percentages to tokens."""
    result = {}
    if agent == "antigravity":
        def visit(node, path):
            if isinstance(node, list):
                for i, item in enumerate(node):
                    visit(item, f"{path}/{i}")
            elif isinstance(node, dict):
                for key, value in node.items():
                    if key in ("remainingFraction", "remainingPercent", "remainingPercentage",
                               "remaining_fraction", "remaining_percent", "remaining_percentage"):
                        n = percent(value, 1 if "fraction" in key.lower() else 100)
                        if n is not None:
                            result[f"{path}/{key}"] = n
                    elif key not in ("credits", "contextWindow", "context_window"):
                        visit(value, f"{path}/{key}")
        visit(data, "")
        return result

    if agent == "codex":
        limits = data.get("rateLimits") or {}
        if data.get("ordinaryUsageAllowed") is False or limits.get("spendControlReached"):
            return {"blocked": 0}
        names, usage, reset = ("primary", "secondary"), "usedPercent", "resetsAt"
    else:
        limits = data.get("rate_limits") or {}
        names, usage, reset = ("five_hour", "seven_day"), "used_percentage", "resets_at"
    for key in names:
        obj = limits.get(key) or {}
        used = percent(obj.get(usage))
        if used is not None and (obj.get(reset) is None or obj[reset] > now):
            result[key] = 100 - used
    return result


def strategy(current, previous):
    if not current:
        return "unknown", "Quota unavailable."
    remaining = min(current.values())
    margin = min(capacity(current, previous).values())
    if remaining <= 5:
        return "close", "Stop expanding edits. Verify current changes locally and report gaps now."
    if margin <= 10:
        return "finish", "Finish and test the current unit. Defer optional work."
    if margin <= 30:
        return "narrow", "Prioritize a working result. Limit retries and defer optional polish."
    return "normal", "Prioritize dependencies and deliver working increments. Reserve time for tests."


def read_live(agent):
    if agent == "codex":
        return codex_usage()
    if agent == "antigravity":
        return json.loads(subprocess.check_output(
            [shutil.which("agy") or "agy", "usage", "--json"], timeout=6, stderr=subprocess.DEVNULL))
    return {}


def save(path, state):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as f:
        json.dump(state, f)
    os.replace(f.name, path)


def project_key(root):
    return hashlib.sha256(str(root.resolve()).encode()).hexdigest()


def limited_enabled(root, agent):
    if agent not in AGENTS:
        return False
    entry = Path.home() / ".guardian/projects" / f"{project_key(root)}.{agent}.json"
    try:
        return json.loads(entry.read_text(encoding="utf-8-sig")).get("limited") is True
    except (OSError, ValueError, AttributeError):
        return False


def cache_path(directory, agent, session):
    return directory / hashlib.sha256(f"{agent}:{session}".encode()).hexdigest()


def cached_reading(agent, session):
    if agent not in AGENTS or not session:
        return {}
    path = cache_path(Path.home() / ".guardian" / "subscriptions", agent, session)
    try:
        state = json.loads(path.read_text(encoding="utf-8-sig"))
        ttl = 120 if agent == "claude" else CACHE_SECONDS
        if 0 <= time.time() - state["at"] < ttl:
            return state
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}


def handle(agent, event, payload, directory, now, *, auto_plan=False):
    session = payload.get("session_id") or payload.get("conversationId")
    if not session:
        return {} if event != "status" else "Guardian: unknown"
    path = cache_path(directory, agent, session)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Parallel tool completions must not duplicate a poll or a notification.
    with exclusive_lock(path.with_suffix(".lock")):
        return update(agent, event, payload, path, now, auto_plan=auto_plan)


def observe_progress(history, steps, state, values):
    """Use explicit transitions only. Never infer completion from a tool call."""
    opening = state.pop("observing", None)
    if not values:
        return
    changed = False
    reading = {k: state[k] for k in ("at", "values", "epoch", "session_key")}
    for step in steps:
        status = step.get("status")
        if status not in ("in_progress", "completed"):
            continue
        group = group_key(history.root, step)
        matches = opening and (opening["group"], opening["id"]) == (group, step["step_id"])
        if status == "completed" and matches:
            history.record(step, opening["reading"], reading)
            changed = True
        if status == "in_progress":
            state["observing"] = opening if matches else {
                "group": group, "id": step["step_id"], "reading": reading
            }
    return changed


def session_plan(root, steps, values, previous, state, history):
    """Do not spend one cached low-quota reading on successive outcomes."""
    plan = project_plan(root, steps, values, previous, history=history,
                        allow_limited=state.get("allow_limited", False))
    prior = state.get("limited_bundle", {})
    if (plan["mode"] == "limited" and prior.get("at") == state.get("at")
            and not set(plan["selected"]).issubset(prior.get("steps", []))):
        plan.update(mode="refresh", deferred=plan["selected"] + plan["deferred"], selected=[])
    return plan


def plan_signature(steps):
    return hashlib.sha256(json.dumps(steps, sort_keys=True).encode()).hexdigest()


def plan_message(path, values, previous, state, history, *, auto_prompt=False, can_plan=False):
    if not path.is_file():
        state.pop("observing", None)
        if state.pop("plan_message", None):
            return "Guardian: plan file removed. Confirm scope before new work."
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        plan = session_plan(history.root, data["steps"], values, previous, state, history)
        if plan["mode"] == "verification":
            if plan["reason"] != "sync":
                state.pop("observing", None)
        elif observe_progress(history, data["steps"], state, values):
            plan = session_plan(history.root, data["steps"], values, previous, state, history)
        mode = plan["mode"]
        # Only a real user prompt can retire an automatic plan. Tool events
        # and Antigravity model invocations are not new user requests.
        if path.parent == history.root / ".guardian" / "plans":
            signature = plan_signature(data["steps"]) if mode == "complete" else None
            if state.get("retired_plan") != signature:
                state.pop("retired_plan", None)
                state.pop("renewal_sent", None)
            if signature and (auto_prompt or state.get("retired_plan") == signature):
                state["retired_plan"] = signature
                state.pop("plan_message", None)
                if not auto_prompt or not can_plan or state.get("renewal_sent"):
                    return ""
                state["renewal_sent"] = True
                relative = path.relative_to(history.root).as_posix()
                return (f"Guardian: only for new multi-step work, replace the finished {relative} "
                        "before edits. Reset progress. Re-estimate costs including tests.")
        if mode == "verification":
            reason = {"missing": "Include this milestone ID in the plan.",
                      "sync": "HEAD passed. Update the plan before continuing.",
                      "order": "Align prerequisites and active work with the milestone order.",
                      "unverified": "Current HEAD lacks acceptance. Check guardian verified."}
            message = (f"Guardian: pause before advancing past {plan['milestone']}. "
                       + reason[plan["reason"]])
            if strategy(values, previous)[0] in ("close", "finish", "unknown"):
                message += " No new work. Report gaps."
        elif mode == "blocked" and plan["missing_costs"]:
            message = ("Guardian: insufficient history. Supply quota_cost before new work for "
                       + ", ".join(plan["missing_costs"][:5]) + ".")
        elif mode in ("blocked", "unknown"):
            message = "Guardian: plan fit unconfirmed. Defer new work and review required costs and quota."
        elif mode == "close":
            message = "Guardian: no new edits. Verify locally and report gaps now."
        elif mode == "finish":
            message = "Guardian: pause the planned backlog. Verify current work."
        elif mode == "refresh":
            message = "Guardian: wait for a fresh quota reading before starting another outcome."
        elif mode == "limited":
            steps = plan["selected"]
            state["limited_bundle"] = {"at": state["at"], "steps": steps}
            message = (f"Guardian [limited] next: {steps[0]}. Only this tested outcome: "
                       f"{steps[-1]}. Set in_progress before work, completed after checks. Stop there.")
        elif mode == "complete":
            message = "Guardian: plan exhausted. Report checks and stop."
        else:
            steps = plan["selected"]
            message = f"Guardian [{mode}] next: {steps[0]}. "
            if len(steps) > 1:
                message += f"Selected: {', '.join(steps[:8])}. "
            if plan["deferred"]:
                message += f"Report {len(plan['deferred'])} deferred. "
            message += "Set in_progress before work, completed after checks."
    except (ValueError, TypeError, KeyError, OSError):
        state.pop("observing", None)
        message = "Guardian: invalid subscription plan. Check dependencies and costs before new work."
    if state.get("plan_message") == message:
        return ""
    state["plan_message"] = message
    return message


def planning_instruction(relative):
    return (
        f"Guardian: only for multi-step work, write {relative} before edits. "
        'Example {"steps":[{"step_id":"list","cost_group":"ui","quota_cost":{"*":5},'
        '"dependencies":[],"optional":false,"deliverable":true}]}. '
        "Only requested steps. Budget quota points conservatively including tests. "
        "Only usable outcomes are deliverable. Never commit plans. "
        "No plan for questions or single edits. Stop when done."
    )


def update(agent, event, payload, path, now, *, auto_plan=False):
    try:
        state = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        state = {}
    root = Path(payload.get("cwd") or os.getcwd())
    if event != "status" or "project" not in state:
        state["project"] = project_key(root)
    state["agent"] = agent
    state["session_key"] = path.name
    age = now - state.get("at", 0)
    if event == "status" or (agent != "claude" and not ("at" in state and 0 <= age < CACHE_SECONDS)):
        try:
            data = payload if event == "status" else read_live(agent)
            values = windows(agent, data, now)
            resets = {}
            if agent in ("claude", "codex"):
                limits = data.get("rate_limits" if agent == "claude" else "rateLimits") or {}
                for name in values:
                    bucket = limits.get(name) or {}
                    resets[name] = bucket.get("resets_at", bucket.get("resetsAt"))
        except (ValueError, TypeError, AttributeError, OSError, subprocess.SubprocessError):
            values, resets = {}, {}
        previous = state.get("values", {}) if 0 <= age < 300 else {}
        if (not values or values.keys() != previous.keys() or resets != state.get("resets")
                or any(values[w] > previous[w] for w in values)):
            state["epoch"] = now
            previous = {}
        state["resets"] = resets
        if agent == "codex" and values:
            state["minutes"] = {w: (limits.get(w) or {}).get("windowDurationMins") for w in values}
        if values != previous:
            state["previous"] = previous
        if values:
            state["last_success"] = {"at": now, "values": values}
        state.update(at=now, values=values)
        samples = state.get("samples", [])
        if not samples or now - samples[-1][0] >= 30 or samples[-1][1] != values:
            samples.append([now, values])
            state["samples"] = samples[-240:]
        save(path, state)
        age = 0
    state.setdefault("epoch", state.get("at"))
    values = state.get("values", {}) if 0 <= age < 120 else {}
    mode, advice = strategy(values, state.get("previous", {}))
    remaining = f"{min(values.values()):.1f}% minimum observed" if values else "unknown"
    if event == "status":
        return f"Guardian: {remaining} ({mode})"
    # Silence is the default. Missing telemetry cannot lift a previous limit.
    sent = state.get("sent", "normal")
    messages = []
    was_enabled = state.get("allow_limited", False)
    state["allow_limited"] = limited_enabled(root, agent)
    observing = state.get("observing")
    limited = state.get("limited_bundle")
    manual = root / ".guardian" / "subscription-plan.json"
    plan_path = manual
    low_intro = False
    can_plan = False
    auto_prompt = False
    prior = (state.get("retired_plan"), state.get("renewal_sent"))
    if auto_plan and not manual.exists():
        relative = f".guardian/plans/{path.name[:20]}.json"
        plan_path = root / relative
        auto_prompt = event == "UserPromptSubmit"
        can_plan = mode != "close" and (
            mode != "finish" or (state["allow_limited"] and
                                 min(capacity(values, state.get("previous", {})).values()) >= 2))
        if (not state.get("planning_intro") and not plan_path.exists()
                and can_plan
                and event in ("UserPromptSubmit", "SessionStart", "PreInvocation")):
            if mode == "finish":
                low_intro = True
                intro = (f"Guardian: Low quota. Finish active work first. For new edits plan at {relative}. "
                         'Example {"steps":[{"step_id":"fix","quota_cost":{"*":2},"deliverable":true}]}. '
                         "Estimate points including tests. Link dependencies. Wait for selection before edits. "
                         "Never commit plans. Skip questions.")
            else:
                intro = planning_instruction(relative)
            names = milestone_names(root)
            if names:
                intro += (" Include these ordered acceptance step_ids: " + ", ".join(names)
                          + ". Link prerequisites. Mark each completed only after HEAD passes its check.")
            messages.append(intro)
            state["planning_intro"] = True
    notice = plan_message(plan_path, values, state.get("previous", {}), state,
                          History(root, agent, path.parent), auto_prompt=auto_prompt,
                          can_plan=can_plan and mode != "unknown")
    if notice:
        messages.append(notice)
    if not state.get("introduced") and event in ("SessionStart", "UserPromptSubmit"):
        if (root / ".git" / "guardian" / "settings.json").is_file():
            messages.append("Work in small usable increments. If authorized, commit each separately "
                            "and check Guardian verification before starting another. Never publish drafts.")
            state["introduced"] = True
    new_boundary = auto_prompt and state.get("retired_plan") != prior[0] and state.get("retired_plan")
    if mode != "unknown" and (sent != mode or (new_boundary and mode in ("close", "finish"))):
        if mode == "normal":
            advice = ("Quota recovered. The previous plan is finished." if state.get("retired_plan")
                      else "Quota recovered. Resume the requested plan.")
        if not notice and not low_intro and not (mode == "normal" and state.get("plan_message")):
            messages.append(f"Guardian [{mode}] {advice}")
        state["sent"] = mode
    if not messages:
        if (state.get("sent", "normal") != sent or state.get("observing") != observing
                or prior != (state.get("retired_plan"), state.get("renewal_sent"))
                or state.get("limited_bundle") != limited or state["allow_limited"] != was_enabled):
            save(path, state)
        return {}
    message = " ".join(messages)
    # Count emitted context only, without logging prompts or forcing silent writes.
    counts = state.get("guidance_counts", {})
    if counts.get("project") != state["project"]:
        counts = {"project": state["project"], "since": now, "messages": 0, "bytes": 0}
    counts["messages"] += 1
    counts["bytes"] += len(message.encode("utf-8"))
    state["guidance_counts"] = counts
    state["last_guidance"] = {"at": now, "message": message}
    save(path, state)
    if agent == "antigravity":
        return {"injectSteps": [{"systemMessage": {"systemMessage": message}}]}
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": message}}


def windows_command(executable, script, agent, event, auto_plan):
    # Forward slashes keep Windows paths usable under Git Bash as well.
    exe = executable.replace("\\", "/")
    path = script.replace("\\", "/")
    args = ["-X", "utf8", path, agent, event]
    if auto_plan and event != "status":
        args.append("--auto-plan")
    if agent == "claude" and event != "status":
        return {"type": "command", "command": exe, "args": args}
    if any(c in exe + path for c in '&|^%!$`"\r\n'):
        raise ValueError("Choose a Python and checkout path without shell expansion characters")
    # A quoted executable alone is a string in PowerShell.
    if agent == "claude" and " " in exe:
        exe = "python"
    program = f'"{exe}"' if any(c in exe for c in " ()") else exe
    return {"type": "command", "command": f'{program} -X utf8 "{path}" {agent} {event}'
            + (" --auto-plan" if auto_plan and event != "status" else "")}


def configuration(agent, *, auto_plan=False):
    base = shlex.join([sys.executable, str(Path(__file__).resolve()), agent])

    def command(event):
        if os.name == "nt":
            return windows_command(sys.executable, str(Path(__file__).resolve()), agent, event, auto_plan)
        suffix = " --auto-plan" if auto_plan and event != "status" else ""
        return {"type": "command", "command": f"{base} {event}{suffix}"}

    if agent == "antigravity":
        return {"guardian": {key: [command(key)] for key in ("SessionStart", "PreInvocation")}}
    config = {"hooks": {key: [{"hooks": [command(key)]}]
                        for key in ("UserPromptSubmit", "PostToolUse")}}
    if agent == "claude":
        config["statusLine"] = command("status")
    return config


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("agent", choices=AGENTS)
    parser.add_argument("event", choices=["config", "check", "status", "SessionStart",
                                         "PreInvocation", "UserPromptSubmit", "PostToolUse"])
    parser.add_argument("--auto-plan", action="store_true")
    args = parser.parse_args()
    if args.event == "config":
        print(json.dumps(configuration(args.agent, auto_plan=args.auto_plan), indent=2))
        return
    if args.event == "check":
        if args.agent == "claude":
            print("Claude requires statusLine input from a subscription session.")
            return
        binary = "agy" if args.agent == "antigravity" else "codex"
        if not shutil.which(binary):
            parser.error(f"{binary} missing from PATH")
        try:
            values = windows(args.agent, read_live(args.agent), time.time())
        except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
            values = {}
        print(f"Minimum remaining: {min(values.values()):.1f}%" if values else "Quota unknown")
        return
    result = handle(args.agent, args.event, json.load(sys.stdin),
                    Path.home() / ".guardian" / "subscriptions", time.time(), auto_plan=args.auto_plan)
    print(result if isinstance(result, str) else json.dumps(result))


if __name__ == "__main__":
    main()
