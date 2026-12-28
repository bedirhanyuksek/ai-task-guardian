import json
from pathlib import Path
import runpy
import subprocess
import sys

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "examples" / "compare_quota.py"


def test_peer_burn_is_visible_only_after_first_delivery(monkeypatch):
    monkeypatch.setattr(sys, "path", list(sys.path))
    replay = runpy.run_path(str(SCRIPT))["replay"]
    tasks = (("one", 4, 2), ("two", 8, 4))
    initial = replay("initial", tasks, 20, 70, 1, 10)
    live = replay("live", tasks, 20, 70, 1, 10)
    assert initial["completed"] == live["completed"] == ["one"]
    assert initial["interrupted"] == "two"
    assert initial["spent"] == {"primary": 10, "secondary": 5}
    assert live["interrupted"] is None
    assert live["remaining"] == {"primary": 6, "secondary": 68}


def test_exact_boundary_and_hidden_overhead(monkeypatch):
    monkeypatch.setattr(sys, "path", list(sys.path))
    replay = runpy.run_path(str(SCRIPT))["replay"]
    args = ("buffered", (("unit", 4, 2),), 12, 70, 3, 0)
    assert replay(*args)["completed"] == ["unit"]
    assert replay(*args, overhead=0.25)["interrupted"] == "unit"


@pytest.mark.parametrize("flags,count", [([], 720), (["--stress"], 288), (["--extreme"], 720)])
def test_comparison_uses_matched_cases(tmp_path, flags, count):
    results = json.loads(subprocess.check_output(
        [sys.executable, "-I", "-S", SCRIPT, "--json", *flags], cwd=tmp_path, text=True))
    for baseline in ("initial", "live"):
        assert results["0"]["all"][baseline] == results["0.25"]["all"][baseline]
    for report in results.values():
        for policy, stats in report["all"].items():
            assert stats["runs"] == count
            assert stats["interrupted"] <= stats["exhausted"]
            assert stats["full"] * 3 <= stats["completed"] <= 3 * (count - stats["idle"])
            for key in ("completed", "interrupted", "idle", "runs"):
                assert stats[key] == report["solo"][policy][key] + report["peer"][policy][key]
