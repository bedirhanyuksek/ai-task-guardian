"""Smoke checks for the Python checkout launcher without Bash or installed packages."""
import json
from pathlib import Path
import subprocess
import sys

from task_guardian.subscriptions import windows_command

ROOT = Path(__file__).resolve().parents[2]


def test_checkout_launcher(tmp_path):
    def run(*args):
        return subprocess.check_output(
            [sys.executable, "-I", "-S", "-X", "utf8", ROOT / "guardian.py", *args],
            cwd=tmp_path, encoding="utf-8")

    assert "Offline simulation" in run("demo")
    assert "automatic planning" in run("start", "--help")
    project = tmp_path / "Örnek proje"
    project.mkdir()
    assert project.name in run("monitor", "--project", project)
    assert "not configured" in run("doctor", "--project", project, "--dry-run")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"steps": [
        {"step_id": "ready", "deliverable": True, "quota_cost": {"*": 1}}
    ]}), encoding="utf-8-sig")
    args = ("plan", plan, "--remaining", '{"weekly":8}')
    assert json.loads(run(*args))["mode"] == "finish"
    assert json.loads(run(*args, "--limited"))["mode"] == "limited"


def test_windows_commands_with_spaces():
    exe = r"C:\Program Files\Python\python.exe"
    script = r"C:\Örnek proje\subscriptions.py"
    rule = windows_command(exe, script, "codex", "PostToolUse", True)
    assert rule["command"] == ('"C:/Program Files/Python/python.exe" -X utf8 '
                               '"C:/Örnek proje/subscriptions.py" codex PostToolUse --auto-plan')
    rule = windows_command(exe, script, "claude", "UserPromptSubmit", True)
    assert rule["args"][2] == "C:/Örnek proje/subscriptions.py"
    assert rule["args"][-1] == "--auto-plan"
    status = windows_command(exe, script, "claude", "status", True)
    assert status["command"].endswith('"C:/Örnek proje/subscriptions.py" claude status')
