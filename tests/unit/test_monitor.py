import json
import os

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


def test_audit_counts_only_emitted_guidance(tmp_path, monkeypatch):
    from unittest.mock import Mock

    poll = Mock(side_effect=[{"rateLimits": {"primary": {"usedPercent": used}}}
                             for used in (20, 97)])
    monkeypatch.setattr(hooks, "read_live", poll)
    event = {"session_id": "audit", "cwd": str(tmp_path), "prompt": "private input"}
    cache = tmp_path / "cache"
    first, silent, last = [
        hooks.handle("codex", "UserPromptSubmit", event, cache, t, auto_plan=True)
        for t in (100, 101, 135)
    ]
    assert silent == {}
    size = sum(len(r["hookSpecificOutput"]["additionalContext"].encode()) for r in (first, last))
    report = display(tmp_path, cache, 140, audit=True)
    assert f"2 messages, {size} UTF-8 bytes" in report
    assert "1/1 intervals" in report and "77 pp" in report
    assert poll.call_count == 2
    path = hooks.cache_path(cache, "codex", "audit")
    assert "private input" not in path.read_text()
    legacy = json.loads(path.read_text())
    del legacy["guidance_counts"]
    path.write_text(json.dumps(legacy))
    assert "total unknown" in display(tmp_path, cache, 140, audit=True)


def test_audit_ignores_resets_gaps_and_incomplete_pairs():
    from task_guardian.monitor import observed_drops

    assert observed_drops([[1, {"weekly": 5}]]) == ({}, 0)
    assert observed_drops([
        [1, {"weekly": 5}], [2, {"weekly": 100}], [302, {"weekly": 70}],
        [303, {}], [304, {"weekly": 68}], [305, {"weekly": 60, "short": 55}],
        [306, {"weekly": 59, "short": 53}],
    ]) == ({"weekly": 1, "short": 2}, 1)


def test_monitor_focus_and_old_complete_plan(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    monkeypatch.setattr(hooks, "read_live", lambda _: {
        "rateLimits": {"primary": {"usedPercent": 88, "resetsAt": 900}}})
    for session, at in [("older", 100), ("current", 200)]:
        hooks.handle("codex", "UserPromptSubmit", {"cwd": str(tmp_path), "session_id": session},
                     cache, at)
    key = hooks.cache_path(cache, "codex", "current").name
    old = hooks.cache_path(cache, "codex", "older").name[:8]
    plan = tmp_path / ".guardian/plans" / (key[:20] + ".json")
    plan.parent.mkdir(parents=True)
    plan.write_text(json.dumps({"steps": [{"step_id": "old-task", "status": "completed"}]}))
    view = display(tmp_path, cache, 205)
    assert "Current request status unknown" in view and "old-task" not in view
    assert old in view and "Earlier readings" in view
    assert "Last guidance" in view and "resets" in view
    assert view.count("12.0%") == 1
    focused = display(tmp_path, cache, 205, session=key[:8])
    assert "old-task" in focused and old not in focused
    assert "STALE" in display(tmp_path, cache, 205, session=old)
    assert "No matching" in display(tmp_path, cache, 205, session="unknown")


def test_watch_fits_small_terminal_without_scrolling():
    from task_guardian.monitor import fit_line, watch_frame

    assert fit_line("a界b", 4) == "a界"
    frame = watch_frame("latest\nquota\nplan\nextra\nolder", 46, 4)
    assert "latest" in frame and "plan" in frame and "+2 lines" in frame
    assert "older" not in frame and "\n" not in frame
    assert "\033[4;1H" in frame and "\033[5;1H" not in frame


def test_live_watch_restores_terminal_after_two_frames(tmp_path, monkeypatch):
    from io import StringIO
    from task_guardian import monitor

    output = StringIO()
    monkeypatch.setattr(output, "isatty", lambda: True)
    monkeypatch.setattr(monitor.sys, "stdout", output)
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setattr(monitor, "live_terminal", lambda: True)
    monkeypatch.setattr(monitor.shutil, "get_terminal_size", lambda: os.terminal_size((60, 8)))
    frames = iter(["latest", "updated"])
    monkeypatch.setattr(monitor, "display", lambda *a, **kw: next(frames))
    def tick(seconds):
        if "updated" in output.getvalue():
            raise KeyboardInterrupt
    monkeypatch.setattr(monitor.time, "sleep", tick)
    monitor.main(["--watch", "--project", str(tmp_path)])
    text = output.getvalue()
    assert text.count("\033[?1049h") == 1
    assert text.count("\033[1;1H") == 2
    assert text.endswith("\033[?25h\033[?1049l")
    assert "\n" not in text


def test_noninteractive_watch_prints_once(tmp_path, capsys):
    from task_guardian import monitor

    monitor.main(["--watch", "--project", str(tmp_path)])
    result = capsys.readouterr()
    assert result.out.count("GUARDIAN") == 1 and "\033" not in result.out
    assert "one snapshot" in result.err


def test_step_audit_compares_shared_drop_and_restarts_after_reset(tmp_path, monkeypatch):
    from unittest.mock import Mock

    cache = tmp_path / "cache"
    plan = tmp_path / ".guardian/subscription-plan.json"
    plan.parent.mkdir()
    step = {"step_id": "save", "status": "in_progress", "quota_cost": {"*": 7}}
    plan.write_text(json.dumps({"steps": [step]}))
    readings = [{"rateLimits": {"primary": {"usedPercent": used, "windowDurationMins": 300,
                                             "resetsAt": reset},
                               "secondary": {"usedPercent": 5, "windowDurationMins": 10080}}}
                for used, reset in [(30, 900), (45, 900), (46, 1800)]]
    poll = Mock(side_effect=readings)
    monkeypatch.setattr(hooks, "read_live", poll)

    def report(t):
        hooks.handle("codex", "PostToolUse", {"cwd": str(tmp_path), "session_id": "a"}, cache, t)
        return display(tmp_path, cache, t, audit=True)

    assert "No comparable readings" in report(100)
    view = report(135)
    assert "5 hours  15 pp drop  ·  step estimate 7 pp  ·  above estimate" in view
    assert "weekly  0 pp drop" in view and "all chats, not task cost" in view
    assert "step estimate" not in display(tmp_path, cache, 136)
    step["step_id"] = "different"
    plan.write_text(json.dumps({"steps": [step]}))
    assert "No comparable readings" in display(tmp_path, cache, 137, audit=True)
    step["step_id"] = "save"
    plan.write_text(json.dumps({"steps": [step]}))
    reset = report(170)
    assert "No comparable readings" in reset and "0/0 intervals" in reset
    assert "above estimate" not in reset
    assert poll.call_count == 3
