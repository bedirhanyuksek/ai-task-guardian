"""Integration tests for the Typer CLI."""

import json
from pathlib import Path

from typer.testing import CliRunner

from task_guardian.cli.app import app

runner = CliRunner()


def test_cli_init_demo_status_resume_report(tmp_path: Path) -> None:
    res_init = runner.invoke(app, ["init", "--project-root", str(tmp_path)])
    assert res_init.exit_code == 0
    assert "Initialized AI Task Guardian" in res_init.stdout

    res_demo = runner.invoke(
        app, ["demo", "--project-root", str(tmp_path), "--budget", "12000"]
    )
    assert res_demo.exit_code == 0
    assert "Tamamlanan görevler" in res_demo.stdout

    res_status = runner.invoke(
        app, ["status", "--project-root", str(tmp_path), "--session-id", "demo_session"]
    )
    assert res_status.exit_code == 0
    assert "demo_session" in res_status.stdout

    res_resume = runner.invoke(
        app, ["resume", "--project-root", str(tmp_path), "--session-id", "demo_session"]
    )
    assert res_resume.exit_code == 0
    assert "Resuming from" in res_resume.stdout

    res_report = runner.invoke(
        app, ["report", "--project-root", str(tmp_path), "--session-id", "demo_session"]
    )
    assert res_report.exit_code == 0
    assert "Son checkpoint" in res_report.stdout


def test_cli_resume_execute_completes_demo_session(tmp_path: Path) -> None:
    res_demo = runner.invoke(
        app, ["demo", "--project-root", str(tmp_path), "--budget", "9000"]
    )
    assert res_demo.exit_code == 0
    assert "2 bekleyen adım kaldı" in res_demo.stdout

    res_exec = runner.invoke(
        app,
        [
            "resume",
            "--project-root",
            str(tmp_path),
            "--session-id",
            "demo_session",
            "--execute",
            "--budget",
            "30000",
        ],
    )
    assert res_exec.exit_code == 0
    assert "Resuming from" in res_exec.stdout
    assert "Tamamlanan görevler: 3" in res_exec.stdout
    assert "tüm adımlar tamamlandı ve doğrulandı" in res_exec.stdout


def test_cli_run_with_json_plan_and_resume(tmp_path: Path) -> None:
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(
        json.dumps(
            {
                "task_id": "custom_task",
                "task_description": "Run custom JSON plan",
                "steps": [
                    {"step_id": "a1", "title": "Prepare config", "estimated_tokens": 3000},
                    {
                        "step_id": "a2",
                        "title": "Build feature",
                        "dependencies": ["a1"],
                        "estimated_tokens": 3000,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    res_run = runner.invoke(
        app,
        [
            "run",
            "--plan",
            str(plan_file),
            "--project-root",
            str(tmp_path),
            "--session-id",
            "plan_sess",
            "--provider",
            "mock",
            "--budget",
            "8500",
        ],
    )
    assert res_run.exit_code == 0
    assert "Session: plan_sess" in res_run.stdout
    assert "a1: Prepare config" in res_run.stdout
    assert "a2: Build feature" in res_run.stdout
    assert "1 bekleyen adım kaldı" in res_run.stdout

    res_resume = runner.invoke(
        app,
        [
            "resume",
            "--project-root",
            str(tmp_path),
            "--session-id",
            "plan_sess",
            "--execute",
            "--budget",
            "20000",
        ],
    )
    assert res_resume.exit_code == 0
    assert "Tamamlanan görevler: 2" in res_resume.stdout
    assert "tüm adımlar tamamlandı ve doğrulandı" in res_resume.stdout


def test_cli_mcp_config_outputs_valid_json(tmp_path: Path) -> None:
    res = runner.invoke(app, ["mcp-config", "--project-root", str(tmp_path)])
    assert res.exit_code == 0
    payload = json.loads(res.stdout)
    server_cfg = payload["mcpServers"]["ai-task-guardian"]
    assert server_cfg["args"] == ["-m", "task_guardian.mcp.server"]
    assert server_cfg["env"]["PYTHONPATH"].endswith("/src")


def test_cli_install_mcp_custom_config_path(tmp_path: Path) -> None:
    target_cfg = tmp_path / "mcp_config.json"
    res = runner.invoke(
        app,
        ["install-mcp", "--project-root", str(tmp_path), "--config-path", str(target_cfg)],
    )
    assert res.exit_code == 0
    assert "Installed MCP server" in res.stdout
    data = json.loads(target_cfg.read_text(encoding="utf-8"))
    assert "ai-task-guardian" in data["mcpServers"]


def test_cli_setup_initializes_guardian_state(tmp_path: Path) -> None:
    res = runner.invoke(app, ["setup", "--project-root", str(tmp_path), "--client", "auto"])
    assert res.exit_code == 0
    assert "Initialized AI Task Guardian" in res.stdout
    assert (tmp_path / ".guardian" / "guardian.db").exists()


def test_resume_execute_cannot_simulate_real_session(tmp_path):
    from task_guardian.mcp.server import GuardianMCPServer

    GuardianMCPServer()._handle_start_session({
        "project_root": str(tmp_path), "session_id": "live", "task_id": "feature",
        "task_description": "Build feature", "steps": [{"step_id": "a", "title": "Build"}],
    })
    args = ["resume", "--project-root", str(tmp_path), "--session-id", "live"]
    result = runner.invoke(app, [*args, "--execute"])
    assert result.exit_code == 2 and "simulation only" in result.output
    assert "Start step a" in runner.invoke(app, args).stdout


def test_start_current_project(tmp_path, monkeypatch):
    from task_guardian import hook_setup

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(hook_setup.Path, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(hook_setup.shutil, "which", lambda _: "/bin/client")
    result = runner.invoke(app, ["start", "--agent", "antigravity"])
    assert result.exit_code == 0, result.output
    assert "guardian monitor" in result.output
    assert not (tmp_path / ".codex").exists()
    assert not (tmp_path / ".claude").exists()
    assert "--auto-plan" in (tmp_path / ".agents/hooks.json").read_text()
