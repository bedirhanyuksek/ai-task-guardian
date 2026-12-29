import json

import pytest

from task_guardian import hook_setup as setup


@pytest.mark.parametrize("agent", setup.TARGETS)
def test_roundtrip(tmp_path, monkeypatch, agent):
    monkeypatch.setattr(setup.shutil, "which", lambda _: "/bin/client")
    monkeypatch.setattr(setup, "codex_read", lambda *_: {})
    path = tmp_path / setup.TARGETS[agent][0]
    path.parent.mkdir()
    original = {"other": True, "hooks": {"PostToolUse": [{"hooks": []}]}}
    path.write_text(json.dumps(original))
    setup.manage(tmp_path, agent, "install", True)
    assert json.loads(path.read_text()) == original
    setup.manage(tmp_path, agent, "install", False)
    assert setup.manage(tmp_path, agent, "doctor", False).startswith("configured")
    assert setup.manage(tmp_path, agent, "install", False) == "unchanged"
    setup.manage(tmp_path, agent, "uninstall", False)
    assert json.loads(path.read_text()) == original


@pytest.mark.parametrize("text", ["invalid json", '{"statusLine":{"command":"custom"}}'])
def test_preserves_custom_config(tmp_path, monkeypatch, text):
    monkeypatch.setattr(setup.shutil, "which", lambda _: "/bin/client")
    monkeypatch.setattr(setup, "codex_read", lambda *_: {})
    path = tmp_path / setup.TARGETS["claude"][0]
    path.parent.mkdir()
    path.write_text(text)
    with pytest.raises(ValueError):
        setup.manage(tmp_path, "claude", "install", False)
    assert path.read_text() == text


@pytest.mark.parametrize("agent", setup.TARGETS)
def test_enable_planning_without_duplicate_hooks(tmp_path, monkeypatch, agent):
    monkeypatch.setattr(setup.shutil, "which", lambda _: "/bin/client")
    monkeypatch.setattr(setup, "codex_read", lambda *_: {})
    path = tmp_path / setup.TARGETS[agent][0]
    setup.manage(tmp_path, agent, "install", False)
    setup.manage(tmp_path, agent, "install", False, True)
    assert json.loads(path.read_text()) == setup.configuration(agent, auto_plan=True)
    assert "auto-plan" in setup.manage(tmp_path, agent, "doctor", False)
    assert setup.manage(tmp_path, agent, "install", False, True) == "unchanged"
    setup.manage(tmp_path, agent, "install", False)
    assert json.loads(path.read_text()) == setup.configuration(agent)
    setup.manage(tmp_path, agent, "install", False, True)
    setup.manage(tmp_path, agent, "uninstall", False)
    assert json.loads(path.read_text()) == {}


def test_auto_plan_installer_entrypoint(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(setup.shutil, "which", lambda _: "/bin/client")
    monkeypatch.setattr(setup, "codex_read", lambda *_: {})
    monkeypatch.setattr(setup.Path, "home", lambda: tmp_path / "home")
    options = ["codex", "--project", str(tmp_path)]
    assert setup.main(["install", *options, "--auto-plan"]) == 0
    assert setup.main(["doctor", *options]) == 0
    assert "configured (auto-plan)" in capsys.readouterr().out
    assert setup.main(["uninstall", *options]) == 0


def test_only_trust_exact_project_commands(tmp_path, monkeypatch):
    spec = setup.configuration("codex", auto_plan=True)
    items = [dict(eventName=event, command=groups[0]["hooks"][0]["command"],
                  sourcePath=str(tmp_path / ".codex/hooks.json"), trustStatus="trusted", enabled=True)
             for event, groups in spec["hooks"].items()]
    def read(method, params):
        assert method == "hooks/list" and params == {"cwds": [str(tmp_path)]}
        return {"data": [{"cwd": str(tmp_path), "hooks": items}]}
    monkeypatch.setattr(setup, "codex_read", read)
    assert "all 2" in setup.codex_review(tmp_path, spec)
    items[0]["trustStatus"] = "modified"
    assert "1/2" in setup.codex_review(tmp_path, spec)
    items[0]["command"] = "other"
    assert "unconfirmed" in setup.codex_review(tmp_path, spec)


def test_limited_mode_is_private_and_opt_in(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(setup.shutil, "which", lambda _: "/bin/client")
    monkeypatch.setattr(setup.Path, "home", lambda: tmp_path / "home")
    options = ["codex", "--project", str(tmp_path), "--auto-plan"]
    assert setup.main(["install", *options]) == 0
    path = tmp_path / setup.TARGETS["codex"][0]
    original = path.read_bytes()
    assert setup.main(["install", *options, "--limited", "--dry-run"]) == 0
    assert not setup.limited_enabled(tmp_path, "codex")
    assert setup.main(["install", *options, "--limited"]) == 0
    assert setup.limited_enabled(tmp_path, "codex")
    assert not setup.limited_enabled(tmp_path, "claude")
    assert path.read_bytes() == original
    capsys.readouterr()
    assert setup.main(["doctor", "codex", "--project", str(tmp_path), "--dry-run"]) == 0
    assert "experimental limited" in capsys.readouterr().out
    assert setup.main(["install", *options]) == 0
    assert not setup.limited_enabled(tmp_path, "codex")


def test_start_detects_clients_and_keeps_local_preferences(tmp_path, monkeypatch, capsys):
    import shlex
    from unittest.mock import Mock

    root = tmp_path / "test app"
    root.mkdir()
    monkeypatch.setattr(setup.Path, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(setup.shutil, "which", lambda name: None if name == "agy" else "/bin/client")
    check = Mock(return_value={})
    monkeypatch.setattr(setup, "codex_read", check)
    args = ["start", str(root)]
    assert setup.main([*args, "--dry-run"]) == 0
    assert not list(root.iterdir()) and not (tmp_path / "home").exists()
    check.assert_not_called()
    setup.register(root, "codex", "install", limited=True)
    assert setup.main(args) == 0
    assert setup.limited_enabled(root, "codex")
    assert not setup.limited_enabled(root, "claude")
    assert not (root / ".agents").exists()
    output = capsys.readouterr().out
    assert "Codex hook trust unconfirmed" in output
    command = shlex.split(output.splitlines()[-1])
    assert command[-4:] == ["monitor", "--project", str(root), "--watch"]
    assert setup.main(args) == 0
    for name in ("codex", "claude"):
        data = json.loads((root / setup.TARGETS[name][0]).read_text())
        assert data == setup.configuration(name, auto_plan=True)
    assert check.call_count == 2


def test_start_reports_missing_clients_and_preserves_conflicts(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(setup.Path, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(setup.shutil, "which", lambda _: None)
    assert setup.start(tmp_path) == 1
    assert "No supported CLI" in capsys.readouterr().err
    monkeypatch.setattr(setup.shutil, "which", lambda _: "/bin/client")
    settings = tmp_path / setup.TARGETS["claude"][0]
    settings.parent.mkdir()
    original = '{"statusLine":{"command":"custom"}}'
    settings.write_text(original)
    assert setup.start(tmp_path, "claude") == 1
    assert settings.read_text() == original
    assert not (tmp_path / "home").exists()
    assert "custom statusLine preserved" in capsys.readouterr().err
