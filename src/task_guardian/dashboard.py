"""Read-only loopback dashboard for one project."""
import argparse
import errno
from http.client import HTTPConnection, HTTPException
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import time

from .monitor import sessions
from .subscriptions import project_key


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
                body = json.dumps(dict(project=root.name, guardian_project=project_key(root), now=now,
                    protected=(root / ".git/guardian/settings.json").is_file(),
                    sessions=sessions(root, directory, now)), allow_nan=False).encode()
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
        return response.status == 200 and json.loads(response.read(2_000_000)).get("guardian_project") == project_key(root)
    except (HTTPException, OSError, ValueError, AttributeError):
        return False
    finally:
        conn.close()


def announce(root, port, launch):
    url = f"http://127.0.0.1:{port}/"
    print(f"Guardian · {root.name} · {url}", flush=True)
    if launch and not webbrowser.open(url):
        print("Open the local URL above in your browser.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="Open in your default browser")
    args = parser.parse_args(argv)
    root = args.project.resolve()
    if not root.is_dir() or not 0 <= args.port <= 65535:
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
