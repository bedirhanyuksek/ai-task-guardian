"""Local subscription hooks. No model calls or API keys. See docs/SUBSCRIPTIONS.md."""
import argparse
import fcntl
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

AGENTS = ("codex", "claude", "antigravity")
CACHE_SECONDS = 30


def codex_usage():
    requests = [
        {"id": 1, "method": "initialize", "params": {
            "clientInfo": {"name": "task_guardian", "version": "0.1.0"}}},
        {"method": "initialized"},
        {"id": 2, "method": "account/rateLimits/read"},
    ]
    with subprocess.Popen(["codex", "app-server"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as proc:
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
    # Reserve at least 5 points, or two recent drops in each window for verification.
    capacity = min(v - max(5, 2 * max(0, previous.get(k, v) - v))
                   for k, v in current.items())
    if remaining <= 5:
        return "close", "Stop expanding edits. Verify current changes locally and report gaps now."
    if capacity <= 10:
        return "finish", "Finish and test the current unit. Defer optional work."
    if capacity <= 30:
        return "narrow", "Prioritize a working result. Limit retries and defer optional polish."
    return "normal", "Prioritize dependencies and deliver working increments. Reserve time for tests."


def read_live(agent):
    if agent == "codex":
        return codex_usage()
    if agent == "antigravity":
        return json.loads(subprocess.check_output(
            ["agy", "usage", "--json"], timeout=6, stderr=subprocess.DEVNULL))
    return {}


def save(path, state):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as f:
        json.dump(state, f)
    os.replace(f.name, path)


def handle(agent, event, payload, directory, now):
    session = payload.get("session_id") or payload.get("conversationId")
    if not session:
        return {} if event != "status" else "Guardian: unknown"
    name = hashlib.sha256(f"{agent}:{session}".encode()).hexdigest()
    path = directory / name
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Parallel tool completions must not duplicate a poll or a notification.
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return update(agent, event, payload, path, now)


def update(agent, event, payload, path, now):
    try:
        state = json.loads(path.read_text())
    except (OSError, ValueError):
        state = {}
    age = now - state.get("at", 0)
    if event == "status" or (agent != "claude" and not ("at" in state and 0 <= age < CACHE_SECONDS)):
        try:
            data = payload if event == "status" else read_live(agent)
            values = windows(agent, data, now)
        except (ValueError, TypeError, AttributeError, OSError, subprocess.SubprocessError):
            values = {}
        previous = state.get("values", {}) if age < 300 else {}
        if values != previous:
            state["previous"] = previous
        state.update(at=now, values=values)
        save(path, state)
        age = 0
    values = state.get("values", {}) if 0 <= age < 120 else {}
    mode, advice = strategy(values, state.get("previous", {}))
    remaining = f"{min(values.values()):.1f}% minimum observed" if values else "unknown"
    if event == "status":
        return f"Guardian: {remaining} ({mode})"
    # Silence is the default. Missing telemetry cannot lift a previous limit.
    sent = state.get("sent", "normal")
    messages = []
    if not state.get("introduced") and event in ("SessionStart", "UserPromptSubmit"):
        root = Path(payload.get("cwd") or os.getcwd())
        if (root / ".git" / "guardian" / "settings.json").is_file():
            messages.append("Work in small usable increments. If authorized, commit each separately "
                            "and check Guardian verification before starting another. Never publish drafts.")
            state["introduced"] = True
    if mode != "unknown" and sent != mode:
        if mode == "normal":
            advice = "Quota recovered. Resume the requested plan."
        messages.append(f"Guardian [{mode}] {advice}")
        state["sent"] = mode
    if not messages:
        return {}
    message = " ".join(messages)
    save(path, state)
    if agent == "antigravity":
        return {"injectSteps": [{"systemMessage": {"systemMessage": message}}]}
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": message}}


def configuration(agent):
    base = shlex.join([sys.executable, str(Path(__file__).resolve()), agent])

    def command(event):
        return {"type": "command", "command": f"{base} {event}"}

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
    args = parser.parse_args()
    if args.event == "config":
        print(json.dumps(configuration(args.agent), indent=2))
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
                    Path.home() / ".guardian" / "subscriptions", time.time())
    print(result if isinstance(result, str) else json.dumps(result))


if __name__ == "__main__":
    main()
