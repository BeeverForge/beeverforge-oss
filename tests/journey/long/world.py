"""THE ONE DOOR TO THE MACHINE: commands, HTTP and the clock. A test hands the run another one, and
with it doubles the installer, the CLI, the platform's reads and the models at once."""

from __future__ import annotations

import json
import socket
import subprocess
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from http.client import HTTPConnection, HTTPSConnection
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class Done:
    code: int
    out: str = ""
    err: str = ""


class World:
    def run(self, argv: list[str], *, env: dict[str, str], timeout: float, cwd: str | None = None,
            stdin: str | None = None) -> Done:
        done = subprocess.run(argv, env=env, cwd=cwd, timeout=timeout, capture_output=True,
                              text=True, errors="replace",
                              **({"input": stdin} if stdin is not None
                                 else {"stdin": subprocess.DEVNULL}))
        return Done(done.returncode, done.stdout, done.stderr)

    def http(self, method: str, url: str, *, token: str = "", body: dict | None = None,
             timeout: float) -> tuple[int, object]:
        """`(status, body)`, the body parsed when it is JSON. Raises `OSError` when nothing
        answered."""
        request = Request(url, method=method, data=None if body is None
                          else json.dumps(body).encode())
        request.add_header("Content-Type", "application/json")
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            with urlopen(request, timeout=timeout) as answered:
                status, raw = answered.status, answered.read()
        except HTTPError as refused:
            status, raw = refused.code, refused.read()
        text = raw.decode("utf-8", "replace")
        try:
            return status, json.loads(text)
        except ValueError:
            return status, text

    def browse(self, url: str, *, timeout: float) -> tuple[int, str]:
        """`(status, page)` of `url` as a browser's navigation gets it: redirects followed, each
        host's cookies kept, and a `*.localhost` name taken as this machine, which the system's
        resolver does not do everywhere. No script runs: it is not a browser."""
        cookies: dict[str, dict[str, str]] = {}
        for _ in range(10):
            parts = urlsplit(url)
            host = parts.hostname or ""
            local = host == "localhost" or host.endswith(".localhost")
            make = HTTPSConnection if parts.scheme == "https" else HTTPConnection
            line = make("127.0.0.1" if local else host, parts.port, timeout=timeout)
            try:
                kept = "; ".join(f"{k}={v}" for k, v in cookies.get(host, {}).items())
                line.request("GET", (parts.path or "/") + (f"?{parts.query}" if parts.query else ""),
                             headers={"Host": parts.netloc, **({"Cookie": kept} if kept else {})})
                answered = line.getresponse()
                for one in answered.headers.get_all("Set-Cookie") or []:
                    name, _, value = one.split(";", 1)[0].partition("=")
                    cookies.setdefault(host, {})[name.strip()] = value.strip()
                moved = answered.headers.get("Location")
                if answered.status in (301, 302, 303, 307, 308) and moved:
                    url = urljoin(url, moved)
                    continue
                return answered.status, answered.read().decode("utf-8", "replace")
            finally:
                line.close()
        raise OSError(f"{url} redirects without end")

    def now(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def stamp(self) -> str:
        return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    def free_port(self) -> int:
        with socket.socket() as held:
            held.bind(("127.0.0.1", 0))
            return held.getsockname()[1]
