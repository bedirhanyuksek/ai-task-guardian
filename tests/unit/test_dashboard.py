import errno
from task_guardian import dashboard


def test_open_existing_project(tmp_path, monkeypatch):
    urls = []
    def busy(*args):
        raise OSError(errno.EADDRINUSE, "Already running")
    monkeypatch.setattr(dashboard, "serve", busy)
    monkeypatch.setattr(dashboard, "same_project", lambda root, port: root == tmp_path and port == 8766)
    monkeypatch.setattr(dashboard.webbrowser, "open", lambda url: urls.append(url) or True)
    dashboard.main(["--open", "--port", "8766", "--project", str(tmp_path)])
    assert urls == ["http://127.0.0.1:8766/"]


def test_open_different_project_uses_free_port(tmp_path, monkeypatch):
    from unittest.mock import MagicMock
    server = MagicMock(server_port=12345)
    def occupied(root, port, directory):
        if port:
            raise OSError(errno.EADDRINUSE, "Busy")
        return server
    monkeypatch.setattr(dashboard, "serve", occupied)
    monkeypatch.setattr(dashboard, "same_project", lambda *_: False)
    launch = MagicMock()
    monkeypatch.setattr(dashboard.webbrowser, "open", launch)
    dashboard.main(["--open", "--project", str(tmp_path)])
    launch.assert_called_once_with("http://127.0.0.1:12345/")
    server.serve_forever.assert_called_once()


def test_project_registry_and_latest_observation(tmp_path, monkeypatch):
    from task_guardian import hook_setup as setup, subscriptions
    monkeypatch.setattr(setup.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(setup.shutil, "which", lambda _: "/bin/client")
    cache = tmp_path / ".guardian/subscriptions"
    a, b = tmp_path / "one/app", tmp_path / "two/app"
    for root in [a, b]:
        root.mkdir(parents=True)
        assert setup.main(["install", "codex", "--project", str(root), "--dry-run"]) == 0
    assert dashboard.snapshot(None, cache, 110)["projects"] == []
    for root in [a, b]:
        assert setup.main(["install", "codex", "--project", str(root)]) == 0
    assert setup.main(["install", "claude", "--project", str(b)]) == 0
    subscriptions.handle("claude", "status", {"cwd": str(b), "session_id": "s"}, cache, 100)
    first, second = dashboard.snapshot(None, cache, 110)["projects"]
    assert first["name"] == second["name"] == "app"
    assert first["parent"] == "two" and first["agents"] == ["claude", "codex"]
    assert first["id"] != second["id"] and not second["sessions"]
    assert dashboard.snapshot(a, cache, 110)["projects"] == [second]
    assert setup.main(["uninstall", "codex", "--project", str(b)]) == 0
    assert dashboard.snapshot(None, cache, 110)["projects"][0]["agents"] == ["claude"]
    assert setup.main(["uninstall", "claude", "--project", str(b)]) == 0
    assert dashboard.snapshot(None, cache, 110)["projects"] == [second]
