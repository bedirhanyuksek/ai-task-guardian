"""Smoke checks for the Python checkout launcher without Bash or installed packages."""
import json
import os
import shutil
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


def test_shell_setup_and_monitor(tmp_path):
    """Run the documented shell commands against an isolated, simulated client."""
    windows = os.name == "nt"
    checkout = tmp_path / "Guardian tools"
    project = tmp_path / "Örnek proje"
    project.mkdir()
    checkout.mkdir()
    for name in ("guardian", "guardian.cmd", "guardian.py"):
        shutil.copy2(ROOT / name, checkout)
    for name in ("src", "examples"):
        shutil.copytree(ROOT / name, checkout / name, ignore=shutil.ignore_patterns("__pycache__"))
    binary = tmp_path / ("claude.cmd" if windows else "claude")
    binary.write_text("exit 1\n")
    binary.chmod(0o755)
    shell = [shutil.which("pwsh"), "-NoProfile", "-Command"] if windows else ["/bin/bash", "-c"]
    launcher = r".\guardian.cmd" if windows else "./guardian"
    env = dict(os.environ, HOME=str(tmp_path), USERPROFILE=str(tmp_path), PROJECT=str(project))
    env.pop("PYTHONUTF8", None)
    env["PATH"] = os.pathsep.join([str(tmp_path), str(Path(sys.executable).parent)]
                                  + ([os.path.join(os.environ["SystemRoot"], "System32")]
                                     if windows else ["/bin", "/usr/bin"]))
    if not windows:
        (tmp_path / "python3").symlink_to(sys.executable)
    target = '"$env:PROJECT"' if windows else '"$PROJECT"'

    def run(command):
        return subprocess.check_output([*shell, f"{launcher} {command}"], env=env,
                                       cwd=checkout, encoding="utf-8")

    assert "Offline simulation" in run("demo")
    assert "Preview only" in run(f"start {target} --dry-run")
    assert not list(project.iterdir())
    output = run(f"start {target}")
    assert "configured (auto-plan)" in output
    watch = output.splitlines()[-1].strip()
    assert watch.endswith(" --watch")
    assert "configured (auto-plan)" in run(f"doctor claude --project {target}")
    settings = project / ".claude/settings.local.json"
    config = json.loads(settings.read_text())
    payload = json.dumps({"cwd": str(project), "session_id": "demo",
                          "rate_limits": {"seven_day": {"used_percentage": 94}}})
    result = subprocess.check_output([*shell, config["statusLine"]["command"]], env=env,
                                     cwd=project, input=payload, encoding="utf-8")
    assert "6.0%" in result
    snapshot = subprocess.check_output([*shell, watch.removesuffix(" --watch")], env=env,
                                       cwd=project, encoding="utf-8")
    assert project.name in snapshot and "claude" in snapshot.lower()
    run(f"uninstall --project {target}")
    assert json.loads(settings.read_text()) == {}
