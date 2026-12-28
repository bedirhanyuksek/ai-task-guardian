from task_guardian.cost_history import History, sample
from task_guardian.quota_plan import select


def reading(at, primary, secondary, epoch=1):
    return {"at": at, "epoch": epoch, "values": {"primary": primary, "secondary": secondary}}


def test_reject_ambiguous_samples():
    start = reading(50, 70, 90)
    for end in [None, start, reading(45, 60, 80), reading(80, 70, 89),
                reading(80, 80, 89), reading(80, 55, 80, 2), reading(4000, 55, 80),
                reading(90, 0, 80), {"at": 80, "values": {"primary": 30}, "epoch": 1}]:
        assert sample(start, end) is None


def test_learning_scope_and_cost_floor(tmp_path):
    history = History(tmp_path, "codex", tmp_path)
    task = {"step_id": "one", "cost_group": "form"}
    similar = {"step_id": "two", "cost_group": "form"}
    windows = {"primary": 30, "secondary": 30}
    for i, cost in enumerate([10, 18, 11, 12, 50]):
        assert history.record(task, reading(60*i, 90, 90), reading(60*i+30, 90-cost, 86))
        if i < 2:
            assert not history.estimates([similar], windows)
    plan = select([similar], windows, history=history)
    assert plan["learned"]["two"] == {"samples": 5, "points": {"primary": 18, "secondary": 4}}
    assert plan["selected"] == ["two"]
    assert not select([similar], {"primary": 22, "secondary": 30}, history=history)["selected"]
    for cost in ({"*": 26}, {"primary": 12}, {"*": 1}):
        assert not select([dict(similar, quota_cost=cost)], {"primary": 22, "secondary": 30},
                          history=history)["selected"]
    assert not history.estimates([similar], {"primary": 30})
    assert not History(tmp_path, "claude", tmp_path).estimates([similar], windows)
    assert not History(tmp_path / "other", "codex", tmp_path).estimates([similar], windows)
    assert not history.estimates([dict(similar, cost_group="database")], windows)
    assert not history.record(task, reading(130, 90, 90), reading(155, 60, 88))
    assert history.estimates([similar], windows)["two"]["samples"] == 4


def test_hooks_learn_without_polling_and_ignore_resets(tmp_path):
    import json
    from task_guardian.subscriptions import handle

    directory = tmp_path / "cache"
    path = tmp_path / ".guardian" / "subscription-plan.json"
    path.parent.mkdir()
    payload = {"session_id": "demo", "cwd": str(tmp_path)}
    history = History(tmp_path, "claude", directory)

    def fire(t, used, status, reset=5000):
        reading = {"seven_day": {"used_percentage": used, "resets_at": reset}}
        handle("claude", "status", dict(payload, rate_limits=reading), directory, t)
        path.write_text(json.dumps({"steps": [dict(task, status=status)]}))
        return handle("claude", "PostToolUse", payload, directory, t)

    for i in range(4):
        task = {"step_id": f"form{i}", "cost_group": "form", "quota_cost": {"*": 5}}
        fire(100*i, 10*i, "pending")
        fire(100*i+10, 10*i, "in_progress")
        fire(100*i+50, 10*i+6, "completed", 5500 if i == 0 else 5000)
    task = {"step_id": "next", "cost_group": "form"}
    assert history.estimates([task], {"seven_day": 60})["next"]["samples"] == 3
    assert "[full] next: next" in str(fire(410, 40, "pending"))
    assert not fire(420, 40, "pending")


def test_third_observation_applies_to_next_step_immediately(tmp_path):
    import json
    from task_guardian.subscriptions import handle

    path = tmp_path / ".guardian" / "subscription-plan.json"
    path.parent.mkdir()
    directory = tmp_path / "cache"
    history = History(tmp_path, "claude", directory)
    payload = {"session_id": "session", "cwd": str(tmp_path)}
    task = {"step_id": "old", "cost_group": "form", "status": "in_progress", "quota_cost": {"*": 4}}
    future = {"step_id": "new", "cost_group": "form", "dependencies": ["old"]}
    for at in [10, 50]:
        assert history.record(task, {"at": at, "values": {"seven_day": 90}},
                              {"at": at+20, "values": {"seven_day": 86}})

    def event(t, used):
        path.write_text(json.dumps({"steps": [task, future]}))
        limits = {"seven_day": {"used_percentage": used}}
        handle("claude", "status", dict(payload, rate_limits=limits), directory, t)
        return handle("claude", "PostToolUse", payload, directory, t)

    event(100, 20)
    task["status"] = "completed"
    assert "[full] next: new" in str(event(140, 24))
