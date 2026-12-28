"""Read-only loopback dashboard for one project."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import time

from .monitor import sessions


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
                body = json.dumps(dict(project=root.name, now=now,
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    root = args.project.resolve()
    if not root.is_dir() or not 0 <= args.port <= 65535:
        parser.error("Choose an existing directory and a valid port")
    try:
        with serve(root, args.port, Path.home() / ".guardian/subscriptions") as server:
            print(f"Guardian · {root.name} · http://127.0.0.1:{server.server_port}/", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
