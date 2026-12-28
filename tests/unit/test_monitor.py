import json

from task_guardian import subscriptions as hooks
from task_guardian.cost_history import History
from task_guardian.monitor import display


def test_monitor_reads_only_local_project_and_reports_staleness(tmp_path, monkeypatch):
    root = tmp_path / "project"
    cache = tmp_path / "cache"
    root.mkdir()
    reading = {"rateLimits": {"primary": {"usedPercent": 31, "windowDurationMins": 300}}}
    monkeypatch.setattr(hooks, "read_live", lambda agent: reading)
    event = {"session_id": "chat", "cwd": str(root)}
    hooks.handle("codex", "UserPromptSubmit", event, cache, 100, auto_plan=True)
    monkeypatch.setattr(hooks, "read_live", lambda _: 1 / 0)
    before = display(root, cache, 110)
    assert "waiting" in before and "69.0%" in before and "5 hours" in before
    assert "69.0%" not in display(tmp_path, cache, 110)
    plan = root / ".guardian/subscription-plan.json"
    plan.parent.mkdir()
    plan.write_text(json.dumps({"steps": [{"step_id": "build", "status": "in_progress",
                                           "quota_cost": {"*": 10}}]}))
    after = display(root, cache, 131)
    assert "STALE" in after and "in_progress" in after and "build" in after
    plan.write_text("{")
    assert "invalid" in display(root, cache, 150)


def test_parallel_chat_excluded_even_without_a_plan(tmp_path):
    history = History(tmp_path, "claude", tmp_path)
    hooks.handle("claude", "status", {"session_id": "peer"}, tmp_path, 150)
    start = {"at": 100, "values": {"seven_day": 80}, "session_key": "mine"}
    end = {"at": 200, "values": {"seven_day": 76}}
    assert not history.record({"step_id": "x"}, start, end)
    assert not history.peer_seen(dict(start, at=160), end)
    assert not History(tmp_path, "codex", tmp_path).peer_seen(start, end)


def test_failed_read_does_not_defer_pending_work(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    plan = tmp_path / ".guardian/subscription-plan.json"
    plan.parent.mkdir()
    plan.write_text(json.dumps({"steps": [{"step_id": "task", "quota_cost": {"*": 10}}]}))
    readings = iter([{"remainingPercent": 60}, {}])
    monkeypatch.setattr(hooks, "read_live", lambda _: next(readings))
    for t in [100, 131]:
        hooks.handle("antigravity", "PreInvocation", {"cwd": str(tmp_path), "conversationId": "a"},
                     cache, t)
    text = display(tmp_path, cache, 132)
    assert "unavailable" in text and "Last successful reading (32s ago)" in text
    assert "pending" in text and "deferred" not in text


def test_dashboard_samples_are_bounded_and_guidance_is_saved(tmp_path, monkeypatch):
    from task_guardian.monitor import sessions

    cache = tmp_path / "cache"
    monkeypatch.setattr(hooks, "read_live", lambda _: {"remainingPercent": 4})
    for i in range(242):
        hooks.handle("antigravity", "PreInvocation", {"cwd": str(tmp_path), "conversationId": "x"},
                     cache, 100 + i * 31)
    row, = sessions(tmp_path, cache, 100 + 241 * 31)
    assert len(row["samples"]) == 240
    assert row["guidance"]["at"] == 100
    assert "[close]" in row["guidance"]["message"]
