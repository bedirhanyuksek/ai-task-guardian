"""Unit tests for GuardianMCPServer JSON-RPC 2.0 protocol and tools."""

import json
from pathlib import Path

from task_guardian.mcp.installer import install_mcp_for_clients
from task_guardian.mcp.server import GuardianMCPServer


def _call_tool(server: GuardianMCPServer, name: str, arguments: dict) -> tuple[dict, bool]:
    resp = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )
    assert resp is not None
    result = resp["result"]
    text = result["content"][0]["text"]
    if result["isError"]:
        return {"error": text}, True
    return json.loads(text), False


def test_mcp_initialize_and_tools_list() -> None:
    server = GuardianMCPServer()
    init_resp = server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert init_resp is not None
    assert init_resp["result"]["serverInfo"]["name"] == "ai-task-guardian"

    list_resp = server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert list_resp is not None
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert {
        "guardian_init",
        "guardian_status",
        "guardian_evaluate_policy",
        "guardian_save_checkpoint",
        "guardian_verify",
        "guardian_report",
    }.issubset(tool_names)


def test_mcp_end_to_end_session_lifecycle(tmp_path: Path) -> None:
    server = GuardianMCPServer()

    init_out, is_err = _call_tool(
        server, "guardian_init", {"project_root": str(tmp_path), "budget": 10000}
    )
    assert not is_err
    assert init_out["initialized"] is True

    policy_out, is_err = _call_tool(
        server,
        "guardian_evaluate_policy",
        {
            "project_root": str(tmp_path),
            "session_budget_tokens": 10000,
            "tokens_used": 7000,
            "next_step_estimated_tokens": 3000,
        },
    )
    assert not is_err
    assert policy_out["mode"] in ("completion_priority", "safe_shutdown")

    save_out, is_err = _call_tool(
        server,
        "guardian_save_checkpoint",
        {
            "project_root": str(tmp_path),
            "session_id": "mcp_sess",
            "task_id": "mcp_task",
            "task_description": "Test MCP checkpoint",
            "execution_mode": "safe_shutdown",
            "execution_state": "safe_shutdown",
            "completed_steps": [{"step_id": "s1", "title": "Init module"}],
            "pending_steps": [{"step_id": "s2", "title": "Write tests"}],
            "next_recommended_action": "Resume s2",
            "session_budget_tokens": 10000,
            "tokens_used": 5000,
        },
    )
    assert not is_err
    assert save_out["checkpoint_id"] == "ckpt_0001"

    status_out, is_err = _call_tool(
        server, "guardian_status", {"project_root": str(tmp_path), "session_id": "mcp_sess"}
    )
    assert not is_err
    assert status_out["completed_steps"] == ["s1"]
    assert status_out["pending_steps"] == ["s2"]

    report_out, is_err = _call_tool(
        server, "guardian_report", {"project_root": str(tmp_path), "session_id": "mcp_sess"}
    )
    assert not is_err
    assert report_out["completed_tasks"] == 1
    assert report_out["pending_tasks"] == 1

    verify_out, is_err = _call_tool(
        server,
        "guardian_verify",
        {
            "project_root": str(tmp_path),
            "run_pytest": False,
            "build_cmd": "python3 -c 'print(1)'",
        },
    )
    assert not is_err
    assert verify_out["is_success"] is True
    assert verify_out["build_status"] == "passed"


def test_mcp_installer_preserves_existing_servers_and_auto_detects(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    antigravity_dir = fake_home / ".gemini" / "antigravity"
    antigravity_dir.mkdir(parents=True)
    existing_cfg = antigravity_dir / "mcp_config.json"
    existing_cfg.write_text(
        json.dumps({"mcpServers": {"other-tool": {"command": "echo"}}}),
        encoding="utf-8",
    )

    installed = install_mcp_for_clients(tmp_path, client="auto", home=fake_home)
    assert len(installed) == 1
    client_name, written_path = installed[0]
    assert client_name == "antigravity"
    assert written_path == existing_cfg

    merged = json.loads(existing_cfg.read_text(encoding="utf-8"))
    assert "other-tool" in merged["mcpServers"]
    assert merged["mcpServers"]["ai-task-guardian"]["args"] == ["-m", "task_guardian.mcp.server"]


def test_mcp_stateful_session_auto_transitions_and_resumes_across_restart(tmp_path: Path) -> None:
    server1 = GuardianMCPServer()
    start_out, is_err = _call_tool(
        server1,
        "guardian_start_session",
        {
            "project_root": str(tmp_path),
            "session_id": "auto_sess",
            "task_id": "auto_task",
            "task_description": "Test automatic mode transitions",
            "session_budget_tokens": 9000,
            "steps": [
                {"step_id": "s1", "title": "First step", "estimated_tokens": 3000},
                {"step_id": "s2", "title": "Second step", "dependencies": ["s1"], "estimated_tokens": 3000},
            ],
        },
    )
    assert not is_err
    assert start_out["mode"] == "normal"

    step1, is_err = _call_tool(
        server1, "guardian_next_step", {"project_root": str(tmp_path), "session_id": "auto_sess"}
    )
    assert not is_err
    assert step1["allow_execution"] is True
    assert step1["step"]["step_id"] == "s1"

    request = {"project_root": str(tmp_path), "session_id": "auto_sess", "step_id": "s1"}
    skipped, is_err = _call_tool(server1, "guardian_complete_step", request)
    assert is_err and "verify=true" in skipped["error"]
    (tmp_path / "test_example.py").write_text("def test_example(): assert True")
    done1, is_err = _call_tool(
        server1,
        "guardian_complete_step",
        {
            "project_root": str(tmp_path),
            "session_id": "auto_sess",
            "step_id": "s1",
            "verify": True,
            "tokens_used": 3000,
            "files_touched": ["app.py"],
        },
    )
    assert not is_err
    assert done1["completed_steps"] == 1

    # Next step should automatically trigger safe_shutdown because 6000 left - 5000 reserve < 3000
    step2, is_err = _call_tool(
        server1, "guardian_next_step", {"project_root": str(tmp_path), "session_id": "auto_sess"}
    )
    assert not is_err
    assert step2["allow_execution"] is False
    assert step2["mode"] == "safe_shutdown"
    assert "s1: First step" in step2["report"]["details"]
    assert "s2: Second step" in step2["report"]["details"]

    # Simulate new server / new chat session with fresh budget
    server2 = GuardianMCPServer()
    resumed_step2, is_err = _call_tool(
        server2,
        "guardian_next_step",
        {
            "project_root": str(tmp_path),
            "session_id": "auto_sess",
            "session_budget_tokens": 25000,
        },
    )
    assert not is_err
    assert resumed_step2["allow_execution"] is True
    assert resumed_step2["step"]["step_id"] == "s2"

    done2, is_err = _call_tool(
        server2,
        "guardian_complete_step",
        {
            "project_root": str(tmp_path),
            "session_id": "auto_sess",
            "step_id": "s2",
            "verify": True,
            "tokens_used": 2500,
        },
    )
    assert not is_err
    assert done2["completed_steps"] == 2
    assert done2["pending_steps"] == 0
    assert done2["report"]["outcome"] == "completed"


def test_subscription_admission_from_hook_cache(tmp_path, monkeypatch):
    from task_guardian import subscriptions as hooks

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    clock = [100]
    monkeypatch.setattr(hooks.time, "time", lambda: clock[0])
    server = GuardianMCPServer()
    session = {"session_id": "x", "project_root": str(tmp_path)}
    start, error = _call_tool(server, "guardian_start_session", {
        **session, "task_description": "Feature", "task_id": "x",
        "steps": [
            {"step_id": "extra", "title": "Optional", "optional": True, "quota_cost": {"*": 30}},
            {"step_id": "base", "title": "Core", "quota_cost": {"*": 12}},
        ],
    })
    assert not error and start["next_step"] is None

    def request(server):
        result, error = _call_tool(server, "guardian_next_step", {**session, "agent": "claude"})
        assert not error, result
        return result

    assert not request(server)["allow_execution"]
    hooks.handle("claude", "status", {
        "session_id": "x", "rate_limits": {"seven_day": {"used_percentage": 70}}
    }, tmp_path / ".guardian" / "subscriptions", clock[0])
    result = request(server)
    assert result["step"]["step_id"] == "base"
    assert result["remaining_tokens"] is None
    assert result["subscription_plan"]["deferred"] == ["extra"]
    assert request(server)["step"]["attempts"] == 1
    clock[0] += 121
    assert not request(server)["allow_execution"]
    assert not request(GuardianMCPServer())["allow_execution"]


def test_mcp_learns_verified_costs_and_admits_without_manual_estimate(tmp_path, monkeypatch):
    from task_guardian import subscriptions as hooks
    from task_guardian.core.models import VerificationResult
    from task_guardian.verification.runner import VerificationRunner

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(VerificationRunner, "run_pytest", lambda _: VerificationResult(tests_passed=1))
    clock = [100]
    monkeypatch.setattr(hooks.time, "time", lambda: clock[0])
    server = GuardianMCPServer()

    def refresh(used):
        clock[0] += 40
        hooks.handle("claude", "status", {
            "session_id": "hooks", "rate_limits": {"seven_day": {"used_percentage": used}}
        }, tmp_path / ".guardian" / "subscriptions", clock[0])

    for i in range(4):
        session = {"session_id": f"mcp{i}", "project_root": str(tmp_path)}
        step = {"step_id": f"form{i}", "title": "Form", "cost_group": "form"}
        if i < 3:
            step["quota_cost"] = {"*": 3}
        server._handle_start_session({**session, "task_description": "Feature",
                                      "task_id": "t", "steps": [step]})
        refresh(10*i)
        result = server._handle_next_step({**session, "agent": "claude", "agent_session_id": "hooks"})
        assert result["allow_execution"]
        if i < 3:
            refresh(10*i + 6)
            done = server._handle_complete_step({**session, "step_id": step["step_id"], "verify": True})
            assert done["cost_sample_recorded"]
    assert result["subscription_plan"]["learned"]["form3"]["points"] == {"seven_day": 6}
