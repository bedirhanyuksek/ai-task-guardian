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
