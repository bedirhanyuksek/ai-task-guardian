import json
import subprocess
import sys

import pytest

from task_guardian import subscriptions as sub


def test_codex():
    data = {"rateLimits": {"primary": {"usedPercent": 88}, "secondary": {"usedPercent": 96}}}
    assert sub.windows("codex", data, 1) == {"primary": 12, "secondary": 4}
    data["ordinaryUsageAllowed"] = False
    assert sub.windows("codex", data, 1) == {"blocked": 0}


def test_claude_status(tmp_path):
    payload = {"session_id": "a", "rate_limits": {"seven_day": {"used_percentage": 94},
               "five_hour": {"used_percentage": 100, "resets_at": 200}}}
    def run(event, now):
        return sub.handle("claude", event, payload, tmp_path, now)
    assert "6.0%" in run("status", 300)
    assert "[finish]" in str(run("UserPromptSubmit", 301))
    assert run("PostToolUse", 303) == {}
    assert run("PostToolUse", 421) == {}
    payload["session_id"] = "b"
    assert run("UserPromptSubmit", 302) == {}


def test_antigravity(tmp_path, monkeypatch):
    readings = iter([{"groups": [{"remainingFraction": .7}]}, {"groups": [{"remainingFraction": .4}]}, {}])
    monkeypatch.setattr(sub, "read_live", lambda _: next(readings))
    def run(now):
        return sub.handle("antigravity", "PreInvocation", {"conversationId": "x"}, tmp_path, now)
    assert run(100) == {}
    assert run(105) == {}
    assert "[finish]" in str(run(135))
    assert run(170) == {}


@pytest.mark.parametrize("agent", sub.AGENTS)
def test_config(agent):
    output = subprocess.check_output([sys.executable, sub.__file__, agent, "config"])
    assert json.loads(output) == sub.configuration(agent)


def test_invalid():
    assert sub.windows("antigravity", {"remainingFraction": 20}, 1) == {}
    assert sub.windows("claude", {"rate_limits": {"five_hour": {"used_percentage": True}}}, 1) == {}
    assert sub.strategy({"a": 0}, {})[0] == "close"
    assert sub.strategy({"a": 32}, {})[0] == "narrow"


def test_quiet_session(tmp_path, monkeypatch):
    from unittest.mock import Mock

    def usage(used):
        return {"rateLimits": {"primary": {"usedPercent": used}}}

    read = Mock(side_effect=[usage(10), usage(94), {}, usage(94), usage(10)])
    monkeypatch.setattr(sub, "read_live", read)

    def run(tick):
        event = "UserPromptSubmit" if tick % 2 else "PostToolUse"
        return sub.handle("codex", event, {"session_id": "x"}, tmp_path, tick)

    emitted = [r["hookSpecificOutput"]["additionalContext"] for t in range(150) if (r := run(t))]
    assert read.call_count == 5
    assert len(emitted) == 2
    assert "[finish]" in emitted[0] and "[normal]" in emitted[1]
    assert all(len(message) < 100 for message in emitted)


def test_parallel_tools(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from unittest.mock import Mock
    read = Mock(return_value={"remainingPercent": 4})
    monkeypatch.setattr(sub, "read_live", read)
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: sub.handle(
            "antigravity", "PreInvocation", {"conversationId": "x"}, tmp_path, 1), range(16)))
    assert sum(bool(r) for r in results) == 1
    read.assert_called_once()


@pytest.mark.parametrize("agent", sub.AGENTS)
def test_auto_plan_intro_and_session_scope(tmp_path, monkeypatch, agent):
    import re
    from unittest.mock import Mock

    read = Mock(return_value={"remainingPercent": 23, "rateLimits": {"primary": {"usedPercent": 77}}})
    monkeypatch.setattr(sub, "read_live", read)
    event = "SessionStart" if agent == "antigravity" else "UserPromptSubmit"

    def run(session):
        payload = {"cwd": str(tmp_path), "session_id": session}
        if agent == "claude":
            payload["rate_limits"] = {"seven_day": {"used_percentage": 77}}
            sub.handle(agent, "status", payload, tmp_path / "cache", 101)
        return sub.handle(agent, event, payload, tmp_path / "cache", 102, auto_plan=True)

    first = str(run("chat-a"))
    relative = re.search(r"\.guardian/plans/[a-f0-9]+\.json", first).group()
    assert "multi-step" in first
    assert run("chat-a") == {}
    plan = tmp_path / relative
    plan.parent.mkdir(parents=True)
    plan.write_text(json.dumps({"steps": [
        {"step_id": "list", "deliverable": True, "quota_cost": {"*": 10}},
        {"step_id": "sync", "dependencies": ["list"], "quota_cost": {"*": 20}},
    ]}))
    assert "[partial] next: list" in str(run("chat-a"))
    assert run("chat-a") == {}
    other = str(run("chat-b"))
    assert relative not in other and "multi-step" in other
    assert read.call_count == (0 if agent == "claude" else 2)


def test_auto_plan_respects_close_and_manual_plans(tmp_path, monkeypatch):
    monkeypatch.setattr(sub, "read_live", lambda _: {"remainingPercent": 3})
    payload = {"cwd": str(tmp_path), "conversationId": "example"}
    def fire(t):
        return str(sub.handle("antigravity", "PreInvocation", payload,
                              tmp_path / "cache", t, auto_plan=True))
    close = fire(10)
    assert "[close]" in close and "multi-step" not in close
    manual = tmp_path / ".guardian" / "subscription-plan.json"
    manual.parent.mkdir()
    manual.write_text(json.dumps({"steps": [{"step_id": "custom", "quota_cost": {"*": 1}}]}))
    monkeypatch.setattr(sub, "read_live", lambda _: {"remainingPercent": 80})
    recovered = fire(50)
    assert "next: custom" in recovered and "multi-step" not in recovered


@pytest.mark.parametrize("agent", ["codex", "claude"])
def test_new_prompt_retires_finished_auto_plan_without_overwriting(tmp_path, monkeypatch, agent):
    from unittest.mock import Mock
    from task_guardian.monitor import display, sessions

    poll = Mock(return_value={"rateLimits": {"primary": {"usedPercent": 10}}})
    monkeypatch.setattr(sub, "read_live", poll)
    cache = tmp_path / "cache"
    payload = {"session_id": "same", "cwd": str(tmp_path), "prompt": "private request"}
    if agent == "claude":
        sub.handle(agent, "status", dict(payload, rate_limits={"seven_day": {"used_percentage": 10}}),
                   cache, 100)
    def fire(event):
        return sub.handle(agent, event, payload, cache, 101, auto_plan=True)

    key = sub.cache_path(cache, agent, "same")
    plan = tmp_path / ".guardian/plans" / (key.name[:20] + ".json")
    plan.parent.mkdir(parents=True)
    old = json.dumps({"steps": [{"step_id": "old", "status": "completed"}]})
    plan.write_text(old)
    assert "plan exhausted" in str(fire("PostToolUse"))
    assert sessions(tmp_path, cache, 102)[0]["plan"] == "complete"
    prompt = str(fire("UserPromptSubmit"))
    assert "replace the finished" in prompt and plan.name in prompt
    assert fire("PostToolUse") == fire("UserPromptSubmit") == {}
    assert plan.read_text() == old
    assert "private request" not in key.read_text()
    row, = sessions(tmp_path, cache, 102)
    assert row["plan"] == "previous" and row["tasks"] == []
    assert "No plan for the latest request" in display(tmp_path, cache, 102)
    step = {"step_id": "new", "quota_cost": {"*": 2}}
    plan.write_text(json.dumps({"steps": [step]}))
    assert "next: new" in str(fire("PostToolUse"))
    assert fire("UserPromptSubmit") == {}
    assert sessions(tmp_path, cache, 102)[0]["tasks"] == [("new", "pending")]
    step["status"] = "completed"
    plan.write_text(json.dumps({"steps": [step]}))
    assert "plan exhausted" in str(fire("PostToolUse"))
    assert "replace the finished" in str(fire("UserPromptSubmit"))
    assert poll.call_count == (1 if agent == "codex" else 0)


def test_plan_renewal_respects_close_recovery_and_manual_override(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    payload = {"session_id": "session", "cwd": str(tmp_path)}
    key = sub.cache_path(cache, "codex", "session")
    plan = tmp_path / ".guardian/plans" / (key.name[:20] + ".json")
    plan.parent.mkdir(parents=True)
    plan.write_text(json.dumps({"steps": [{"step_id": "old", "status": "completed"}]}))
    reads = iter([97, 10])
    monkeypatch.setattr(sub, "read_live", lambda _: {"rateLimits": {"primary": {"usedPercent": next(reads)}}})

    def prompt(now):
        return str(sub.handle("codex", "UserPromptSubmit", payload, cache, now, auto_plan=True))

    assert "[close]" in prompt(100)
    assert prompt(101) == "{}"
    assert "replace the finished" in prompt(131)
    manual = tmp_path / ".guardian/subscription-plan.json"
    manual.write_text(plan.read_text())
    assert "plan exhausted" in prompt(132)
    assert prompt(133) == "{}"


def test_invocation_is_not_a_new_user_request(tmp_path, monkeypatch):
    from task_guardian.monitor import sessions

    monkeypatch.setattr(sub, "read_live", lambda _: {"remainingPercent": 70})
    cache = tmp_path / "cache"
    key = sub.cache_path(cache, "antigravity", "chat")
    path = tmp_path / ".guardian/plans" / (key.name[:20] + ".json")
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"steps": [{"step_id": "done", "status": "completed"}]}))
    payload = {"cwd": str(tmp_path), "conversationId": "chat"}
    for t in (100, 101):
        event = sub.handle("antigravity", "PreInvocation", payload, cache, t, auto_plan=True)
        assert "replace the finished" not in str(event)
    assert sessions(tmp_path, cache, 102)[0]["plan"] == "complete"


@pytest.mark.parametrize("prompt,tools", [("What does this setting do?", 0),
                                          ("Change the button label", 6)])
def test_simple_request_guidance_budget(tmp_path, monkeypatch, prompt, tools):
    from unittest.mock import Mock

    poll = Mock(return_value={"rateLimits": {"primary": {"usedPercent": 20}}})
    monkeypatch.setattr(sub, "read_live", poll)
    payload = {"cwd": str(tmp_path), "session_id": "short", "prompt": prompt}
    cache = tmp_path / "cache"

    def fire(event):
        return sub.handle("codex", event, payload, cache, 100, auto_plan=True)

    intro = fire("UserPromptSubmit")["hookSpecificOutput"]["additionalContext"]
    assert "No plan for questions or single edits" in intro
    assert "Stop when done" in intro
    assert len(intro.encode()) <= 430
    for _ in range(tools):
        assert fire("PostToolUse") == {}
    assert fire("UserPromptSubmit") == {}
    poll.assert_called_once()
    assert not (tmp_path / ".guardian").exists()
    state = sub.cache_path(cache, "codex", "short").read_text()
    assert prompt not in state
    assert json.loads(state)["guidance_counts"]["messages"] == 1


def test_small_plan_stops_with_quota_left(tmp_path, monkeypatch):
    monkeypatch.setattr(sub, "read_live", lambda _: {"rateLimits": {"primary": {"usedPercent": 5}}})
    payload = {"cwd": str(tmp_path), "session_id": "short"}
    plan = tmp_path / ".guardian/subscription-plan.json"
    plan.parent.mkdir()
    step = {"step_id": "fix-label", "quota_cost": {"*": 1}}

    def fire(status):
        plan.write_text(json.dumps({"steps": [dict(step, status=status)]}))
        return sub.handle("codex", "PostToolUse", payload, tmp_path / "cache", 100)

    first = fire("pending")["hookSpecificOutput"]["additionalContext"]
    assert first.count("fix-label") == 1 and "deferred" not in first
    assert fire("in_progress") == {}
    assert "Report checks and stop" in str(fire("completed"))
    assert fire("completed") == {}
