"""Read-only loopback dashboard for installed projects."""
import argparse
import errno
from http.client import HTTPConnection, HTTPException
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import time

from .monitor import sessions
from .hook_setup import TARGETS
from .subscriptions import project_key


def snapshot(root, directory, now):
    roots = {}
    for path in (directory.parent / "projects").glob("*.json"):
        try:
            entry = json.loads(path.read_text())
            folder, agent = Path(entry["root"]), entry["agent"]
            if root and root != folder:
                continue
            if not folder.is_absolute() or not (folder / TARGETS[agent][0]).is_file():
                continue
            if path.name != f"{project_key(folder)}.{agent}.json":
                continue
            roots.setdefault(folder, []).append(agent)
        except (ValueError, KeyError, TypeError, OSError):
            continue
    if root:
        roots.setdefault(root, [])
    projects = []
    for folder, agents in roots.items():
        rows = sessions(folder, directory, now)
        projects.append(dict(id=project_key(folder), name=folder.name, parent=folder.parent.name,
                             agents=sorted(agents), sessions=rows,
                             protected=(folder / ".git/guardian/settings.json").is_file()))
    projects.sort(key=lambda p: (-(p["sessions"][0]["at"] if p["sessions"] else 0), p["name"]))
    return dict(projects=projects, now=now, guardian_project=project_key(root) if root else "all")


def serve(root, port, directory):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            host = f"127.0.0.1:{self.server.server_port}"
            if self.headers.get("Host") != host or self.headers.get("Sec-Fetch-Site") == "cross-site":
                self.send_error(403)
                return
            if self.path == "/":
                mime = "text/html"
                body = Path(__file__).with_name("dashboard.html").read_bytes()
            elif self.path == "/state":
                mime = "application/json"
                now = time.time()
                body = json.dumps(snapshot(root, directory, now), allow_nan=False).encode()
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; connect-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def same_project(root, port):
    conn = HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        conn.request("GET", "/state")
        response = conn.getresponse()
        return response.status == 200 and json.loads(response.read(2_000_000)).get("guardian_project") == (project_key(root) if root else "all")
    except (HTTPException, OSError, ValueError, AttributeError):
        return False
    finally:
        conn.close()


def announce(root, port, launch):
    url = f"http://127.0.0.1:{port}/"
    name = root.name if root else "Projects"
    print(f"Guardian · {name} · {url}", flush=True)
    if launch and not webbrowser.open(url):
        print("Open the local URL above in your browser.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, help="Show only this project")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="Open in your default browser")
    args = parser.parse_args(argv)
    root = args.project.resolve() if args.project else None
    if (root and not root.is_dir()) or not 0 <= args.port <= 65535:
        parser.error("Choose an existing directory and a valid port")
    try:
        directory = Path.home() / ".guardian/subscriptions"
        try:
            server = serve(root, args.port, directory)
        except OSError as exc:
            if not args.open or exc.errno != errno.EADDRINUSE:
                raise
            if same_project(root, args.port):
                announce(root, args.port, True)
                return
            server = serve(root, 0, directory)
        with server:
            announce(root, server.server_port, args.open)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
