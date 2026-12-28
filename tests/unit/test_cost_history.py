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
