"""Test the dependency-free offline quick start from outside the checkout."""
from pathlib import Path
import subprocess
import sys


def test_replay(tmp_path):
    script = Path(__file__).resolve().parents[2] / "examples/replay_quota.py"
    lines = subprocess.check_output([sys.executable, "-I", "-S", script], cwd=tmp_path,
                                    text=True).splitlines()[2:]
    assert [row.split()[1] for row in lines] == ["full", "core", "partial", "finish", "close"]
    assert lines[2].split() == ["31%", "partial", "storage,", "list", "search,", "export"]


def test_interruption_comparison(tmp_path):
    import json

    script = Path(__file__).resolve().parents[2] / "examples/compare_interruptions.py"
    results = json.loads(subprocess.check_output(
        [sys.executable, "-I", "-S", script, "--json"], cwd=tmp_path, text=True))
    by_policy = {result["policy"]: result for result in results}
    expected = {
        "batch": ([0, 0, 0, 2], 1),
        "increments": ([1, 1, None, 2], 3),
        "clean-git": ([1, 1, 1, 2], 6),
        "guardian": ([1, 1, 1, 2], 7),
    }
    for policy, (delivery, checks) in expected.items():
        trial = by_policy[policy]
        assert [r["working"] for r in trial["rows"]] == [1, None, 2, 2]
        assert [r["delivery"] for r in trial["rows"]] == delivery
        assert trial["checks"] == checks
