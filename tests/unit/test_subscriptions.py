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
