"""Serve the dashboard locally.

Deliberately a plain static file server on the loopback interface. The
dashboard is only ever reading a JSON file that `playrate build` already
wrote, so there's nothing here worth a web framework — and nothing here that
should be reachable from outside this machine.
"""
from __future__ import annotations

import http.server
import socketserver
import threading
import webbrowser
from functools import partial

from .paths import insights_path, web_dir


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):  # noqa: A003 - stdlib signature
        pass

    def end_headers(self):
        # The data file changes on every build; a cached copy is worse than useless.
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def serve(port: int = 8777, open_browser: bool = True) -> int:
    root = web_dir()
    if not (root / "index.html").exists():
        print(f"No dashboard found at {root}. Is the repo checkout complete?")
        return 1
    if not insights_path().exists():
        print("No data yet — run `playrate collect` first.")
        return 1

    handler = partial(_QuietHandler, directory=str(root))
    socketserver.TCPServer.allow_reuse_address = True

    for attempt in range(10):
        try:
            httpd = socketserver.TCPServer(("127.0.0.1", port + attempt), handler)
        except OSError:
            continue
        break
    else:
        print(f"Could not bind a port near {port}.")
        return 1

    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    print(f"playrate dashboard on {url}")
    print("Ctrl-C to stop.")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        httpd.server_close()
    return 0
