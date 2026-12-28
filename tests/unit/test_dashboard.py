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
