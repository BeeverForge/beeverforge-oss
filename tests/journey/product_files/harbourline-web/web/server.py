"""The page, and the door to the booking service."""

from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

PAGE = Path(__file__).with_name("index.html")


def serve(api: str, *, port: int = 3000, host: str = "0.0.0.0") -> ThreadingHTTPServer:
    def ask(path: str, body: bytes | None = None) -> tuple[int, bytes]:
        try:
            with urlopen(api + path, body, timeout=10) as answered:
                return answered.status, answered.read()
        except HTTPError as refused:
            return refused.code, refused.read()
        except (URLError, OSError):
            return 502, b'{"refused": "the booking service does not answer"}'

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def answer(self, status: int, said: bytes, kind: str = "application/json") -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(said)))
            self.end_headers()
            self.wfile.write(said)

        def do_GET(self):
            if self.path == "/":
                self.answer(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/version":
                status, said = ask("/version")
                theirs = json.loads(said) if status == 200 else {}
                mine = {"harbourline-web": os.environ.get("BUILD_COMMIT", "")}
                self.answer(200, json.dumps({**theirs, **mine}).encode())
            elif self.path.startswith("/api/"):
                self.answer(*ask(self.path[4:]))
            else:
                self.answer(404, b'{"refused": "there is nothing here"}')

        def do_POST(self):
            if not self.path.startswith("/api/"):
                self.answer(404, b'{"refused": "there is nothing here"}')
                return
            self.answer(*ask(self.path[4:],
                             self.rfile.read(int(self.headers.get("Content-Length") or 0))))

    return ThreadingHTTPServer((host, port), Handler)
