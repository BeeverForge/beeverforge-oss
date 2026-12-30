"""The core's log names no credential that reached the core in an address, or in a handshake's headers.

The server wrote the address of every request and socket whole, and the gate reads a credential from
`?token=`: the panel opened its live stream that way, so the log held the credential of whoever opened
the panel. A log is read by more people, and kept in more places, than a credential may be.

THE RULES THIS FILE HOLDS, against a real `beeverforge serve` that raw sockets talk to, because a
client library writes an address its own way and the log has to hold for any client:

  · the value of `?token=` is on no line the server writes, for a request answered or refused, for a
    socket accepted, refused or closed, in the readable line and in JSON, however the name is
    written; and the rest of the line is there, so the log still says what was asked;
  · the addresses of the other doors carry a credential too (an invitation, a login on its way back,
    a preview's key), and their values are withheld by the same place;
  · with `BEEVERFORGE_LOG_LEVEL=DEBUG` the socket's library writes the handshake's headers, so the
    cookie and the `Authorization` header are withheld there;
  · whichever logger writes it, and in an exception's text as in a message.

Every credential here is made up, and holds the word `madeup` so that one look finds any of them.
"""

from __future__ import annotations

import base64
import contextlib
import json
import logging
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from beeverforge.observability import logs
from tests.test_every_process_the_deployment_starts_logs_with_a_time_a_level_and_a_name import (
    _a_fresh_process,
)

ROOT = Path(__file__).resolve().parents[1]
GOOD = "madeup-panel-credential"
WRONG = "madeup-of-somebody-else"

#: `(what it is, the query sent, the query the log says)`, each at an address the core answers.
SPELLINGS = [
    ("alone", f"token={GOOD}", "token=***"),
    ("in the middle of others", f"project=demo&token={GOOD}&tick=2", "project=demo&token=***&tick=2"),
    ("twice", f"token={WRONG}&a=1&token={GOOD}", "token=***&a=1&token=***"),
    ("one letter encoded", f"%74oken={GOOD}", "%74oken=***"),
    ("every letter encoded", f"%74%6F%6b%65%6E={GOOD}&a=1", "%74%6F%6b%65%6E=***&a=1"),
    ("in capitals", f"Token={GOOD}&a=1", "Token=***&a=1"),
    ("its value encoded", "token=madeup%26rest%20of%2Bit&a=1", "token=***&a=1"),
    ("its value in punctuation", "token=madeup'(rest);of,it:madeup&a=1", "token=***&a=1"),
    ("inside another address", f"next=%2Fp%3Fa%3D1%26token%3D{GOOD}%26b%3D2&c=3",
     "next=%2Fp%3Fa%3D1%26token%3D***%26b%3D2&c=3"),
    ("empty", "token=&a=1", "token=&a=1"),
]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Served:
    """A `beeverforge serve` of its own, what is sent to it, and what it wrote."""

    def __init__(self, port: int, log: Path) -> None:
        self.port, self.log = port, log

    def _open(self, target: str, *headers: str) -> tuple[socket.socket, bytes]:
        s = socket.create_connection(("127.0.0.1", self.port), timeout=20)
        lines = [f"GET {target} HTTP/1.1", f"Host: 127.0.0.1:{self.port}", *headers, "", ""]
        s.sendall("\r\n".join(lines).encode("latin-1"))
        got = b""
        while b"\r\n\r\n" not in got and (more := s.recv(4096)):
            got += more
        return s, got

    def get(self, target: str, *headers: str) -> int:
        s, got = self._open(target, "Connection: close", *headers)
        s.close()
        return int(got.split(b" ", 2)[1])

    def socket(self, target: str, *headers: str) -> int:
        """Opens the socket and, where it was accepted, closes it as a browser does."""
        key = base64.b64encode(os.urandom(16)).decode()
        s, got = self._open(target, "Upgrade: websocket", "Connection: Upgrade",
                            f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13", *headers)
        status = int(got.split(b" ", 2)[1])
        if status == 101:
            s.sendall(b"\x88\x82\x00\x00\x00\x00\x03\xe8")  # close, 1000, masked with zeros
            with contextlib.suppress(OSError):
                while s.recv(4096):
                    pass
        s.close()
        return status

    def wrote(self, *holding: str) -> str:
        """The whole log, once every sentence of `holding` is in it."""
        deadline = time.monotonic() + 15
        while True:
            text = self.log.read_text(encoding="utf-8")
            missing = [said for said in holding if said not in text]
            if not missing:
                return text
            assert time.monotonic() < deadline, f"the log never said {missing}:\n{text[-6000:]}"
            time.sleep(0.1)


@contextlib.contextmanager
def _serving(where: Path, **more: str):
    """The server as `beeverforge serve` starts it: its own process, its own log, no engine."""
    where.mkdir(parents=True, exist_ok=True)
    (where / "registry.yaml").write_text("projects: {}\n", encoding="utf-8")
    port, log = _free_port(), where / "server.log"
    env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONUNBUFFERED": "1",
           "BEEVERFORGE_REGISTRY": str(where / "registry.yaml"),
           "BEEVERFORGE_BOARD_DB": str(where / "board.db"),
           "BEEVERFORGE_LOG_DIR": str(where / "logs"),
           "BEEVERFORGE_PANEL_TOKEN": GOOD,
           "TEMPORAL_ADDRESS": "127.0.0.1:1", **more}
    served = _Served(port, log)
    with log.open("wb") as out:
        process = subprocess.Popen(
            [sys.executable, "-m", "beeverforge.cli", "serve", "--port", str(port)],
            cwd=where, env=env, stdout=out, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 90
            while True:
                with contextlib.suppress(OSError, IndexError, ValueError):
                    if served.get("/healthz") == 200:
                        break
                if process.poll() is not None or time.monotonic() > deadline:
                    pytest.fail(f"the server did not come up:\n{log.read_text()[-3000:]}")
                time.sleep(0.2)
            yield served
        finally:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


@pytest.fixture(scope="module", params=["text", "json"])
def server(request, tmp_path_factory):
    with _serving(tmp_path_factory.mktemp("served"),
                  BEEVERFORGE_LOG_FORMAT=request.param) as served:
        served.form = request.param
        yield served


def _says(served: _Served, sentence: str) -> str:
    """`sentence` as the server's format writes it."""
    return json.dumps(sentence)[1:-1] if served.form == "json" else sentence


@pytest.mark.parametrize(("sent", "said"), [row[1:] for row in SPELLINGS],
                         ids=[row[0] for row in SPELLINGS])
def test_a_request_is_logged_without_the_credential_in_its_address(server, sent, said):
    server.get(f"/api/v1/projects?{sent}")

    text = server.wrote(_says(server, f'"GET /api/v1/projects?{said} HTTP/1.1"'))
    assert "madeup" not in text


@pytest.mark.parametrize(("sent", "said"), [row[1:] for row in SPELLINGS],
                         ids=[row[0] for row in SPELLINGS])
def test_a_socket_is_logged_without_the_credential_in_its_address(server, sent, said):
    server.socket(f"/api/stream?{sent}")

    text = server.wrote(_says(server, f'"WebSocket /api/stream?{said}"'))
    assert "madeup" not in text


def test_a_socket_accepted_or_refused_still_says_which(server):
    """The two ends of the defect, by what each was answered: the log is as useful as before."""
    assert server.socket(f"/api/stream?token={GOOD}&project=opened") == 101
    assert server.socket(f"/api/stream?token={WRONG}&project=refused") == 403
    assert server.get(f"/api/v1/projects?token={GOOD}&asked=opened") == 200
    assert server.get(f"/api/v1/projects?token={WRONG}&asked=refused") == 401

    text = server.wrote(
        _says(server, '"WebSocket /api/stream?token=***&project=opened" [accepted]'),
        _says(server, '"WebSocket /api/stream?token=***&project=refused" 403'),
        _says(server, '"GET /api/v1/projects?token=***&asked=opened HTTP/1.1" 200'),
        _says(server, '"GET /api/v1/projects?token=***&asked=refused HTTP/1.1" 401'),
        "connection open", "connection rejected")
    assert "madeup" not in text


@pytest.mark.parametrize(("sent", "said"), [
    ("/auth/register?invite=madeup-link", "/auth/register?invite=***"),
    ("/auth/callback?code=madeup-code&state=madeup-state&error=x",
     "/auth/callback?code=***&state=***&error=x"),
    ("/__beeverforge_preview/enter?t=madeup-key&next=api&to=web",
     "/__beeverforge_preview/enter?t=***&next=api&to=web"),
])
def test_the_other_doors_are_logged_without_what_opens_them(server, sent, said):
    server.get(sent)

    text = server.wrote(_says(server, f'"GET {said} HTTP/1.1"'))
    assert "madeup" not in text


@pytest.mark.parametrize("form", ["text", "json"])
def test_at_debug_the_headers_of_a_handshake_are_logged_without_the_credential(tmp_path, form):
    """The panel's socket carries the credential in the cookie, and a program's in the header. The
    level that writes them also writes how each socket was closed."""
    with _serving(tmp_path, BEEVERFORGE_LOG_FORMAT=form, BEEVERFORGE_LOG_LEVEL="DEBUG") as served:
        served.form = form
        assert served.socket("/api/stream?project=cookie",
                             f"Cookie: a=1; beeverforge_token={GOOD}; b=2") == 101
        assert served.socket("/api/stream?project=header", f"Authorization: Bearer {GOOD}") == 101
        assert served.socket(f"/api/stream?token={GOOD}&project=address") == 101

        text = served.wrote("< cookie: ***", "< authorization: ***",
                            "< GET /api/stream?token=***&project=address HTTP/1.1",
                            "< sec-websocket-version: 13", "< CLOSE 1000 (OK)",
                            "connection is CLOSING")
        assert "madeup" not in text


# ── whichever logger writes it ──────────────────────────────────────────────────────────────────

ADDRESS = f"ws://core:8787/api/stream?a=1&token={GOOD}&project=demo"


def _written(monkeypatch, capsys, form: str, say) -> str:
    """What a process whose log `configure` set up writes for `say`."""
    monkeypatch.setenv(logs.FORMAT_VARIABLE, form)
    monkeypatch.delenv(logs.LEVEL_VARIABLE, raising=False)
    monkeypatch.delenv(logs.DEPLOYMENT_VARIABLE, raising=False)
    with _a_fresh_process():
        assert logs.configure()
        say()
    return capsys.readouterr().err


def _an_error_that_quotes_the_address(logger: str) -> None:
    try:
        try:
            raise ValueError(f"no route for {ADDRESS}")
        except ValueError as cause:
            raise RuntimeError(f"could not answer '{ADDRESS}'") from cause
    except RuntimeError:
        logging.getLogger(logger).exception("Exception in ASGI application\n")


@pytest.mark.parametrize("form", ["text", "json"])
@pytest.mark.parametrize("logger", ["uvicorn.error", "uvicorn.asgi", "beeverforge.panel",
                                    "beeverforge.api", "asyncio", "some.library"])
def test_whichever_logger_writes_the_address(monkeypatch, capsys, logger, form):
    def say():
        logging.getLogger(logger).warning("%s could not be answered", ADDRESS)
        logging.getLogger(logger).warning("scope=%s", {"query_string": f"token={GOOD}&a=1".encode()})
        logging.getLogger(logger).warning("where", stack_info=True, extra={"project": ADDRESS})
        _an_error_that_quotes_the_address(logger)

    text = _written(monkeypatch, capsys, form, say)

    assert "madeup" not in text
    assert text.count("a=1&token=***&project=demo") >= 3
    assert "Exception in ASGI application" in text and "RuntimeError" in text


@pytest.mark.parametrize("said", [
    "BEEVERFORGE_OPERATOR_NOTICE_UNTOLD project=demo token=n-1 (no channel)",
    "the list at https://forge.example/pulls?state=open&code=7&t=12 did not answer",
    "BEEVERFORGE_CARD_OUTCOME_UNKNOWN card=7 state=parked",
    "GET /api/v1/tasks/demo?min_cost=2&cursor=abc 200",
    "input_tokens=12 max_token=3 the token = a word, cookie: a biscuit",
])
def test_a_line_with_no_credential_in_an_address_is_written_as_it_was(monkeypatch, capsys, said):
    text = _written(monkeypatch, capsys, "text",
                    lambda: logging.getLogger("beeverforge.panel").warning(said))

    assert text.rstrip("\n").endswith(f"WARNING beeverforge.panel: {said}")


def test_an_event_that_quotes_an_address_stays_json(monkeypatch, capsys):
    """The journal's envelopes are JSON inside a message: what is withheld ends where the text does."""
    envelope = json.dumps({"said": f'open "{ADDRESS.split("&project")[0]}" now', "n": 1})

    text = _written(monkeypatch, capsys, "json",
                    lambda: logging.getLogger("beeverforge.journal").warning(envelope))

    assert json.loads(json.loads(text)["message"]) == {
        "said": 'open "ws://core:8787/api/stream?a=1&token=***" now', "n": 1}


def test_a_long_line_costs_what_its_length_does():
    """Looked for once per place it can start: a line of 1 MB built to be read again and again is
    read in well under a second (0.02 to 0.09 s each, measured)."""
    for hostile in ("?token=" * 150_000, "&token=" + "\\" * 1_000_000, "%25" * 340_000,
                    "&token=" + '"x' * 500_000, "/auth/callback?" * 70_000, "< cookie: " * 100_000):
        began = time.perf_counter()
        logs.without_credentials(hostile)
        assert time.perf_counter() - began < 5, hostile[:20]


def test_the_doors_are_where_the_core_has_them():
    """The names are written in `logs`, which every process imports: held here to who owns them."""
    from beeverforge import preview
    from beeverforge.identity import base, oidc

    assert set(logs.DOORS) == {base.REGISTER_PATH, oidc.CALLBACK_PATH, preview.ENTER_PATH}


def test_every_parameter_the_api_describes_is_no_credential_or_is_withheld():
    """A parameter added later whose name says it lets somebody in is named in `logs`, or fails
    here. `next`, `error` and the like say where to go and what went wrong."""
    described = json.loads((ROOT / "docs" / "reference" / "openapi.json").read_text("utf-8"))
    opens = re.compile(r"token|invite|code|state|secret|key|password|credential|ticket|session", re.I)
    found = {(path, q["name"]) for path, verbs in described["paths"].items()
             for verb in verbs.values() for q in verb.get("parameters", ())
             if q["in"] == "query" and opens.search(q["name"])}

    assert found, "the description was read"
    left = {(path, name) for path, name in found
            if "madeup" in logs.without_credentials(f"GET {path}?a=1&{name}=madeup HTTP/1.1")}
    assert not left, f"written whole in the log: {sorted(left)}"
