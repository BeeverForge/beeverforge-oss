"""The core is held to its own client contract suite over HTTP (#37).

A real `beeverforge serve` process on a free port, a seeded local board, and the command a third
party runs, with the manifest of a whole front end. This is where the event stream is read through a
socket: its envelope, its ordering and its resume.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
import yaml

pytestmark = pytest.mark.slow

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "ci-only-credential"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def server(tmp_path):
    """The API as an operator starts it, holding two local projects and no engine."""
    projects = {name: {"name": name, "repo_path": str(tmp_path), "enabled": True,
                       "tracker": {"kind": "local", "repo": name},
                       "forge": {"kind": "local", "repo": name},
                       "ci": {"kind": "none", "repo": name}} for name in ("demo", "second")}
    (tmp_path / "registry.yaml").write_text(yaml.safe_dump({"projects": projects}))
    port = _free_port()
    env = {**os.environ,
           "PYTHONPATH": str(ROOT),
           "BEEVERFORGE_REGISTRY": str(tmp_path / "registry.yaml"),
           "BEEVERFORGE_BOARD_DB": str(tmp_path / "board.db"),
           "BEEVERFORGE_LOG_DIR": str(tmp_path / "logs"),
           "BEEVERFORGE_PANEL_TOKEN": TOKEN,
           # nothing listens on port 1: the engine is absent here, never a developer's own
           "TEMPORAL_ADDRESS": "127.0.0.1:1",
           "CLIENT_TOKEN": TOKEN}
    address = f"http://127.0.0.1:{port}"
    log = (tmp_path / "server.log").open("w+")
    served = subprocess.Popen(
        [sys.executable, "-m", "beeverforge.cli", "serve", "--port", str(port)],
        cwd=tmp_path, env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        deadline = time.monotonic() + 60
        while True:
            try:
                if httpx.get(f"{address}/healthz", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if served.poll() is not None or time.monotonic() > deadline:
                log.seek(0)
                pytest.fail(f"the server did not come up:\n{log.read()[-3000:]}")
            time.sleep(0.2)
        yield address, env, tmp_path
    finally:
        served.terminate()
        try:
            served.wait(timeout=15)
        except subprocess.TimeoutExpired:
            served.kill()
            served.wait()
        log.close()


def test_a_whole_front_end_holds_against_a_running_server(server):
    address, env, cwd = server

    done = subprocess.run(
        [sys.executable, "-m", "beeverforge.cli", "conformance-client", address,
         "--manifest", str(ROOT / "tests" / "fixtures" / "a_front_end.json"), "--token-env", "CLIENT_TOKEN", "--param", "project=demo"],
        cwd=cwd, env=env, capture_output=True, text=True, timeout=180)

    assert done.returncode == 0, done.stdout + done.stderr
    assert "CONFORMANT — a whole front end" in done.stdout
    # a fresh server: everything the first connection read is in the journal, so all of it comes
    # again on a resume — a count short of it is a loss, and "not checked" is no pass here
    stream = next(line for line in done.stdout.splitlines() if line.startswith("STREAM"))
    words = stream.split()
    read = int(words[1])
    assert read >= 3, stream
    assert f"resumed: {read - 1} of the {read - 1} after the first came again" in stream, stream
