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
    options = ["codex", "--project", str(tmp_path)]
    assert setup.main(["install", *options, "--auto-plan"]) == 0
    assert setup.main(["doctor", *options]) == 0
    assert "configured (auto-plan)" in capsys.readouterr().out
    assert setup.main(["uninstall", *options]) == 0


def test_lite_preserves_existing_instructions(tmp_path, monkeypatch):
    monkeypatch.setattr(setup.shutil, "which", lambda _: "/bin/client")
    path = tmp_path / "AGENTS.md"
    original = b"Existing rules\r\nLine 2"
    path.write_bytes(original)
    args = ["--lite", "--project", str(tmp_path)]
    assert setup.main(["install", *args, "--dry-run"]) == 0
    assert path.read_bytes() == original
    for _ in range(2):
        assert setup.main(["install", *args]) == 0
    assert path.read_text().count("codex advise") == 1
    assert not (tmp_path / ".codex").exists()
    assert setup.main(["install", "codex", "--project", str(tmp_path)]) == 1
    assert setup.main(["uninstall", *args]) == 0
    assert path.read_bytes() == original


def test_lite_does_not_replace_hooks(tmp_path, monkeypatch):
    monkeypatch.setattr(setup.shutil, "which", lambda _: "/bin/client")
    setup.manage(tmp_path, "codex", "install", False, True)
    assert setup.main(["install", "--lite", "--project", str(tmp_path)]) == 1
    assert not (tmp_path / "AGENTS.md").exists()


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
