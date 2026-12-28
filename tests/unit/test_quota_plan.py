import json
from pathlib import Path

import pytest

from task_guardian.quota_plan import select
from task_guardian import subscriptions as hooks


def sample():
    path = Path(__file__).parents[2] / "examples/subscription_plan.json"
    return json.loads(path.read_text())


def test_full_core_and_blocked():
    steps = sample()["steps"]
    assert select(steps, {"primary": 80, "secondary": 50})["mode"] == "full"
    core = select(steps, {"primary": 80, "secondary": 22})
    assert core["selected"] == ["storage", "list", "export"]
    assert core["deferred"] == ["search"]
    assert select(steps, {"primary": 24, "secondary": 80})["mode"] == "blocked"
    assert select(steps, {"primary": 80})["selected"] == []
    assert select(steps, {})["mode"] == "unknown"


def test_only_whole_bundles_and_no_double_counting():
    steps = [
        {"step_id": "main", "dependencies": ["base"], "quota_cost": {"*": 5}},
        {"step_id": "extra", "dependencies": ["base"], "optional": True, "quota_cost": {"*": 5}},
        {"step_id": "base", "optional": True, "quota_cost": {"*": 10}},
    ]
    assert select(steps, {"weekly": 25})["selected"] == ["base", "main", "extra"]
    assert select(steps, {"weekly": 19})["selected"] == []
    steps[-1]["status"] = "completed"
    assert select(steps, {"weekly": 19})["selected"] == ["main", "extra"]


def test_fast_burn_and_active_work():
    steps = sample()["steps"]
    steps[0]["status"] = "in_progress"
    current = {"primary": 40, "secondary": 80}
    assert select(steps, current, {"primary": 65})["selected"] == ["storage"]
    assert select(steps, {"primary": 5, "secondary": 80})["selected"] == []


@pytest.mark.parametrize("deps", [["storage"], ["missing"]])
def test_reject_invalid_graph(deps):
    steps = sample()["steps"]
    steps[0]["dependencies"] = deps
    with pytest.raises(ValueError):
        select(steps, {"primary": 100})


def test_replan_when_file_changes_without_extra_poll(tmp_path, monkeypatch):
    config = tmp_path / ".guardian" / "subscription-plan.json"
    config.parent.mkdir()
    data = sample()
    config.write_text(json.dumps(data))
    from unittest.mock import Mock
    poll = Mock(return_value={"rateLimits": {"primary": {"usedPercent": 20},
                                             "secondary": {"usedPercent": 78}}})
    monkeypatch.setattr(hooks, "read_live", poll)
    def fire():
        return hooks.handle("codex", "PostToolUse", {"cwd": str(tmp_path), "session_id": "1"},
                            tmp_path / "cache", 300)
    assert "[core] next: storage" in str(fire())
    assert fire() == {}
    data["steps"][0]["status"] = "completed"
    config.write_text(json.dumps(data))
    assert "next: list" in str(fire())
    assert fire() == {}
    poll.assert_called_once()


def test_partial_requires_a_whole_usable_milestone():
    steps = [
        {"step_id": "store", "quota_cost": {"*": 5}},
        {"step_id": "list", "dependencies": ["store"], "quota_cost": {"*": 8}},
        {"step_id": "sync", "dependencies": ["list"], "quota_cost": {"*": 30}},
        {"step_id": "polish", "optional": True, "quota_cost": {"*": 1}},
    ]
    assert select(steps, {"weekly": 20})["mode"] == "blocked"
    steps[1]["deliverable"] = True
    partial = select(steps, {"weekly": 20})
    assert partial["mode"] == "partial"
    assert partial["selected"] == ["store", "list"]
    assert partial["deferred"] == ["sync", "polish"]
    assert not select(steps, {"weekly": 17})["selected"]
    assert select(steps, {"weekly": 80})["mode"] == "full"
    steps[0]["status"] = "in_progress"
    assert select(steps, {"weekly": 20})["selected"] == ["store", "list"]
    assert select(steps, {"weekly": 17})["mode"] == "finish"
    steps[0]["status"] = "completed"
    assert select(steps, {"weekly": 20})["selected"] == ["list"]
    steps[1]["status"] = "completed"
    assert select(steps, {"weekly": 20})["mode"] == "blocked"


def limited_plan(steps, current, previous=None, **kwargs):
    return select(steps, current, previous, allow_limited=True, **kwargs)


def test_limited_admits_one_whole_outcome_and_respects_both_windows():
    steps = [
        {"step_id": "large", "quota_cost": {"*": 3}, "deliverable": True},
        {"step_id": "base", "quota_cost": {"*": 1}},
        {"step_id": "small", "quota_cost": {"*": 1}, "deliverable": True, "dependencies": ["base"]},
        {"step_id": "another", "quota_cost": {"*": 1}, "deliverable": True},
    ]
    for remaining in ({"primary": 8, "weekly": 70}, {"primary": 70, "weekly": 8}):
        assert select(steps, remaining)["mode"] == "finish"
        result = limited_plan(steps, remaining)
        assert result["mode"] == "limited"
        assert result["selected"] == ["base", "small"]
        assert result["deferred"] == ["large", "another"]
    assert limited_plan(steps, {"weekly": 5})["mode"] == "close"
    assert limited_plan(steps, {"weekly": 8}, {"weekly": 14})["mode"] == "finish"
    assert limited_plan(steps[:2], {"weekly": 8})["selected"] == []
    steps[0]["status"] = "in_progress"
    assert limited_plan(steps, {"weekly": 8})["selected"] == ["large"]
    assert limited_plan(steps, {"weekly": 8})["mode"] == "finish"


def test_limited_never_guesses_missing_costs_or_ignores_history():
    from unittest.mock import Mock

    step = {"step_id": "x", "deliverable": True}
    quota = {"weekly": 8}
    assert not limited_plan([step], quota)["selected"]
    step["quota_cost"] = {"*": 1}
    assert not limited_plan([dict(step, optional=True)], quota)["selected"]
    history = Mock()
    history.estimates.return_value = {"x": {"points": {"weekly": 4}}}
    assert not limited_plan([step], quota, history=history)["selected"]


def test_low_auto_plan_and_one_delivery_per_cached_reading(tmp_path, monkeypatch):
    from unittest.mock import Mock
    from task_guardian.monitor import display

    poll = Mock(return_value={"rateLimits": {"primary": {"usedPercent": 92}}})
    monkeypatch.setattr(hooks, "read_live", poll)
    cache = tmp_path / "cache"
    payload = {"session_id": "trial", "cwd": str(tmp_path)}

    def fire(t, event="PostToolUse"):
        return hooks.handle("codex", event, payload, cache, t, auto_plan=True)

    from task_guardian.hook_setup import register
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    register(tmp_path, "codex", "install", limited=True)
    intro = str(fire(100, "UserPromptSubmit"))
    assert "Low quota" in intro and "[finish]" not in intro
    path = tmp_path / ".guardian/plans" / (hooks.cache_path(cache, "codex", "trial").name[:20] + ".json")
    path.parent.mkdir(parents=True)
    steps = [{"step_id": key, "deliverable": True, "quota_cost": {"*": 2}} for key in ("a", "b")]
    path.write_text(json.dumps({"steps": steps}))
    assert "[limited] next: a" in str(fire(101))
    assert fire(102) == {}
    steps[0]["status"] = "completed"
    path.write_text(json.dumps({"steps": steps}))
    assert "fresh quota" in str(fire(103))
    assert "Plan: refresh" in display(tmp_path, cache, 103)
    assert fire(104) == {}
    poll.assert_called_once()
    assert "[limited] next: b" in str(fire(131))
    assert poll.call_count == 2
