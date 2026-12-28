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
