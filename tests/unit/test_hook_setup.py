import json

import pytest

from task_guardian import hook_setup as setup


@pytest.mark.parametrize("agent", setup.TARGETS)
def test_roundtrip(tmp_path, monkeypatch, agent):
    monkeypatch.setattr(setup.shutil, "which", lambda _: "/bin/client")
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
    path = tmp_path / setup.TARGETS["claude"][0]
    path.parent.mkdir()
    path.write_text(text)
    with pytest.raises(ValueError):
        setup.manage(tmp_path, "claude", "install", False)
    assert path.read_text() == text


@pytest.mark.parametrize("agent", setup.TARGETS)
def test_enable_planning_without_duplicate_hooks(tmp_path, monkeypatch, agent):
    monkeypatch.setattr(setup.shutil, "which", lambda _: "/bin/client")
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
    options = ["codex", "--project", str(tmp_path)]
    assert setup.main(["install", *options, "--auto-plan"]) == 0
    assert setup.main(["doctor", *options]) == 0
    assert "configured (auto-plan)" in capsys.readouterr().out
    assert setup.main(["uninstall", *options]) == 0
