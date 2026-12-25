"""THE ONE DOOR TO THE MACHINE: commands, HTTP and the clock. A test hands the run another one, and
with it doubles the installer, the CLI, the platform's reads and the models at once."""

from __future__ import annotations

import json
import socket
import subprocess
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.error import HTTPError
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
