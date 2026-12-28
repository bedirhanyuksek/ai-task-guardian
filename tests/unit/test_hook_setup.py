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
