"""#1125 — inside an agent's session the whole suite is not run: the gate runs it.

WHAT HAPPENED. Agents started the whole suite in their own session, where it was ended with the
session's time (cards #653, #669, #699, #700), beside a gate that runs the same suite anyway. Two
such runs in one box were also more memory than it has.

HOW IT IS HELD HERE: the real pytest, with the real pytest-xdist, on a small project, in the box a
coding pass is handed. A process of a run that starts leaves a file; a refused run leaves none. The
cap is reached by calling what its timer calls, from inside the run: no test waits for it.
"""
# ruff: noqa: F811 — `repo` and `project` are fixtures, imported by the names the tests ask for

from __future__ import annotations

import os
import select
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters.agent.base import ticket_brief
from beeverforge.adapters.agent.registry import HARNESSES
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.contracts import Manifest
from beeverforge.orchestrator import session_tests
from beeverforge.orchestrator.context import build_context
from tests.a_session_in_a_box import (
    PYTEST,
    TICKET,
    job_where_the_agent_types,
    project,  # noqa: F401 — the fixture: a small pytest project whose processes sign in
    prompt_handed,
    section,
)
from tests.test_walking_skeleton import (
    _git,
    repo,  # noqa: F401 — the fixture `project` is built on
)

GATE = f"{PYTEST} -q -n 1 -m 'not slow'"
SCOPED = f"{GATE} --tests-for <file or module>"

SCOPED_SHAPES = [
    ("pytest -q -n 1 -m 'a or (b|c)'", "pytest -q -n 1 -m 'a or (b|c)' --tests-for"),
    ("cd api && pytest -q && ./more", "cd api && pytest -q --tests-for"),
    ("pytest -q -n 1 -m 'not slow' && coverage report",
     "pytest -q -n 1 -m 'not slow' --tests-for"),
    ("pytest -q 2>&1 | tail -5", "pytest -q --tests-for"),
    ("pytest -q 2>err.log", "pytest -q --tests-for"),
    ('cd "$APP" && pytest -q && x', 'cd "$APP" && pytest -q --tests-for'),
    ("pytest --cov=x --cov-fail-under=80 && coverage report",
     "pytest --cov=x --cov-fail-under=80 --no-cov --tests-for"),
    ("pytest --cov=x --cov-fail-under=80", "pytest --cov=x --cov-fail-under=80 --no-cov --tests-for"),
    ("uv run pytest -q \\\n  -n 1\n", "uv run pytest -q    -n 1 --tests-for"),
    ("npm test", "")]

UNDERSTOOD_SHAPES = [
    ("pytest -q", "pytest -q"),
    ("pytest -q -n 1 -m 'a or (b|c)'", "pytest -q -n 1 -m 'a or (b|c)'"),
    ("python -m pytest", "python -m pytest"),
    ("/x/.venv/bin/python -m pytest -p no:cacheprovider -q -n 1 -m 'not slow'",
     "/x/.venv/bin/python -m pytest -p no:cacheprovider -q -n 1 -m 'not slow'"),
    ("uv run pytest -q \\\n  -n 1\n", "uv run pytest -q    -n 1"),
    ("FOO=1 python -m pytest -q", "FOO=1 python -m pytest -q"),
    ("cd api && pytest -q", "cd api && pytest -q"),
    ("cd api && cd sub && pytest -q", "cd api && cd sub && pytest -q"),
    ("NAME=v cd api && pytest -q", "NAME=v cd api && pytest -q"),
    ("cd api && pytest -q && ./more", "cd api && pytest -q"),
    ("pytest -q -n 1 -m 'not slow' && coverage report", "pytest -q -n 1 -m 'not slow'"),
    ('cd "$APP" && pytest -q && x', 'cd "$APP" && pytest -q'),
    ("pytest -q 2>&1 | tail -5", "pytest -q"),
    ("pytest -q 2>err.log", "pytest -q"),
    ("pytest -q 2>&1", "pytest -q"),
    ("pytest -q 2>/dev/null && echo ok", "pytest -q"),
    ("pytest -q > out.txt", "pytest -q"),
    ("pytest -q; echo hi", "pytest -q"),
    ("pytest -q || echo hi", "pytest -q"),
    ("pytest tests/unit", "pytest tests/unit"),
    ("pytest -q -k 'a && b'", "pytest -q -k 'a && b'"),
    ("pytest -q -k '&&'", "pytest -q -k '&&'"),
    ("pytest -q '2'>x", "pytest -q '2'"),
    ("pytest --cov=x --cov-fail-under=80 && coverage report",
     "pytest --cov=x --cov-fail-under=80 --no-cov"),
    ("pytest --cov=x --cov-fail-under=80", "pytest --cov=x --cov-fail-under=80 --no-cov"),
]

REFUSED_SHAPES = [
    "(cd api && pytest -q)",
    "{ cd api && pytest -q; }",
    "pytest -q $(echo x)",
    "pytest -q `echo x`",
    "pytest -q <<EOF\nx\nEOF",
    "pytest -q\necho hi",
    "if true; then pytest -q; fi",
    "for f in a; do pytest -q; done",
    "while true; do pytest -q; done",
    "sh -c 'pytest -q'",
    "pytest -q && pytest -q test_1.py",
    "pytest -q \\ \n",
    "pytest -q &",
    "npm test",
]

SHOP = {
    "shop/__init__.py": "", "shop/pricing.py": "TOTAL = 1\n", "shop/alone.py": "",
    "tests/unit/test_total.py": "from shop.pricing import TOTAL\ndef test_total(): assert TOTAL\n",
    "tests/unit/test_stock.py": "def test_stock(): pass\n",
    "tests/slow/test_bill.py": "import shop.pricing\ndef test_bill(): pass\n",
    "pytest.ini": "[pytest]\npythonpath = .\nmarkers =\n    slow: not here\n",
}


@pytest.fixture
def session(project, tmp_path):
    """`type(command, files)`: what a command typed in an agent's session answers, in a checkout
    of the project with these files added. Its gate is `GATE`."""
    def type_(command: str, files: dict[str, str] | None = None, gate: str = GATE):
        for name, text in (files or {}).items():
            (project / name).parent.mkdir(parents=True, exist_ok=True)
            (project / name).write_text(text)
        if files:
            _git(["add", "-A"], project)
            _git(["commit", "-m", "files"], project)
        box = session_tests.for_the_agent(WorktreeSandbox(root=tmp_path / "wt"),
                                          Manifest(validate={"test": gate}))
        ws = box.prepare(repo_path=project, base_branch="main", branch=f"b{len(files or {})}")
        return box.run(workspace=ws, command=command, timeout=120)
    return type_


def _started(tmp_path: Path) -> list[str]:
    return sorted(p.name for p in (tmp_path / "seen").iterdir())


# ═══ a run of everything is refused ═════════════════════════════════════════════════════════════

@pytest.mark.parametrize("everything", ["", "-n 4", "-m 'not slow'", ".", "-k ''", "--maxfail 1", "-x -q"])
def test_a_run_that_names_no_test_is_refused_and_starts_nothing(session, tmp_path, everything):
    rc, out = session(f"{PYTEST} {everything}")

    assert rc == 4, out
    assert _started(tmp_path) == []
    assert "the whole suite is not run in this session" in out
    assert f"\n  {SCOPED}\n" in out, "the command to use instead is not printed"


@pytest.mark.parametrize("some", ["test_1.py", "test_1.py::test_it", "-k test_it", "-n 1 ./test_1.py"])
def test_a_run_that_names_its_tests_starts(session, tmp_path, some):
    rc, out = session(f"{PYTEST} {some}")

    assert rc == 0 and " passed" in out, out
    assert "main" in _started(tmp_path)


def test_the_gate_runs_the_whole_suite_after_an_agent_that_was_refused(
        project, tmp_path):
    agent = job_where_the_agent_types(project, tmp_path, PYTEST, gate=f"{PYTEST} -q -n 1")

    assert agent.rc == 4, agent.out
    assert _started(tmp_path) == ["gw0", "main"], "the gate did not run"


# ═══ the scoped command ═════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("named", ["shop/pricing.py", "shop.pricing", "./shop/pricing.py"])
def test_the_scoped_command_runs_the_tests_that_cover_a_file(session, named):
    rc, out = session(SCOPED.replace("<file or module>", named).replace(" -q ", " -v "), SHOP)

    assert rc == 0 and "2 passed" in out, out
    assert "test_total" in out and "test_bill" in out and "test_stock" not in out


#: a coverage plugin with a floor a few tests cannot reach, registered under pytest-cov's name and
#: read as it reads its own: pytest-cov is no dependency of the platform
COVERAGE_FLOOR = """\
import argparse

import pytest


class Floor:
    options = argparse.Namespace(cov_fail_under=80)

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtestloop(self, session):
        yield
        if self.options.cov_fail_under > 20:
            session.testsfailed += 1


def pytest_load_initial_conftests(early_config):
    early_config.pluginmanager.register(Floor(), "_cov")
"""


@pytest.mark.parametrize("some", ["--tests-for shop/pricing.py", "tests/unit/test_total.py"])
def test_a_coverage_floor_of_the_whole_suite_does_not_fail_a_run_of_some_tests(session, some):
    files = {**SHOP, "floor.py": COVERAGE_FLOOR,
             "pytest.ini": SHOP["pytest.ini"] + "addopts = -p floor\n"}

    rc, out = session(f"{PYTEST} {some}", files)

    assert rc == 0 and " passed" in out, out


def test_it_is_run_from_a_folder_of_the_project_too(session):
    rc, out = session(f"cd shop && {PYTEST} --tests-for pricing.py", SHOP)

    assert rc == 0 and "2 passed" in out, out


def test_a_test_file_named_beside_it_runs_as_well(session):
    rc, out = session(f"{PYTEST} tests/unit/test_stock.py --tests-for shop/pricing.py", SHOP)

    assert rc == 0 and "3 passed" in out, out


def test_a_folder_the_gate_names_is_where_the_tests_are_looked_for(session):
    """`pytest tests/unit` is a gate of the unit tests: its scoped command finds those alone."""
    gate = f"{PYTEST} tests/unit"
    rc, out = session(f"{gate} --tests-for shop/pricing.py", SHOP, gate=gate)

    assert rc == 0 and "1 passed" in out, out


@pytest.mark.parametrize("named, because", [
    ("shop/alone.py", "no test file is known to cover shop/alone.py"),
    ("shop/nothing.py", "there is no such file or module"),
    ("pytest.ini", "no test file is known to cover pytest.ini")])
def test_a_file_no_test_is_known_to_cover_runs_nothing_and_says_so(
        session, tmp_path, named, because):
    rc, out = session(f"{PYTEST} --tests-for {named}", SHOP)

    assert rc == 4 and because in out, out
    assert _started(tmp_path) == []


@pytest.mark.parametrize("gate, scoped", SCOPED_SHAPES)
def test_the_scoped_command_is_the_gates_own(gate, scoped):
    assert session_tests.scoped_command(gate) == (scoped and f"{scoped} <file or module>")


def test_the_scoped_command_is_answered_only_for_gates_it_understands():
    understood, refused = UNDERSTOOD_SHAPES, REFUSED_SHAPES
    assert len(understood) + len(refused) >= 25
    for gate, before in understood:
        answer = session_tests.scoped_command(gate)
        assert answer == f"{before} --tests-for <file or module>", (gate, answer)
        assert answer.startswith(before), (gate, answer)
        runnable = answer.replace("<file or module>", "tests/test_x.py")
        assert subprocess.run(["bash", "-n", "-c", runnable]).returncode == 0, (gate, runnable)
        words = session_tests._words(runnable)
        spans = session_tests._spans(runnable)
        raws = [runnable[start:end] for start, end in spans]
        kinds = [session_tests._kind(word, raw) for word, raw in zip(words, raws, strict=True)]
        at = [i for i, word in enumerate(words) if word.rsplit("/", 1)[-1] == "pytest"]
        assert len(at) == 1, (gate, words)
        start = at[0]
        end = next((i for i in range(start + 1, len(words))
                    if kinds[i] in ("sep", "redir", "op")), len(words))
        assert "--tests-for" in words[start + 1:end], (gate, words)
        assert "tests/test_x.py" in words[start + 1:end], (gate, words)
    for gate in refused:
        assert session_tests.scoped_command(gate) == "", gate


def _printed_in_brief(repo: Path, gate: str) -> list[str]:
    manifest = Manifest(validate={"test": gate})
    said = section(ticket_brief(build_context(manifest, repo, TICKET)))
    return [line[3:-1] for line in said.splitlines()
            if line.startswith("  `") and line.endswith("`")]


def _printed_in_refusal(out: str) -> list[str]:
    _, _, rest = out.partition("files you changed, run\n  ")
    chunk, _, _ = rest.partition("\nor name test files")
    return [line for line in chunk.splitlines()
            if line.strip() and not line.lstrip().startswith("(the project's")]


def test_every_command_the_brief_and_the_refusal_print_is_runnable(project, tmp_path):
    """A gate written over two lines is joined before it is shown (#1125). The rendered brief and
    the refusal print one command for each of the whole table of shapes: it passes `bash -n` and,
    for an understood gate, its shell words are the gate's own arguments plus `--tests-for`."""
    inner = WorktreeSandbox(root=tmp_path / "wt")
    ws = inner.prepare(repo_path=project, base_branch="main", branch="b0")
    for gate, before in UNDERSTOOD_SHAPES:
        rendered = _printed_in_brief(project, gate)
        assert rendered == [" ".join(f"{before} --tests-for <file or module>".split())], gate
        runnable = rendered[0].replace("<file or module>", "tests/test_x.py")
        assert subprocess.run(["bash", "-n", "-c", runnable]).returncode == 0, (gate, runnable)
        assert (session_tests._words(runnable)
                == [*session_tests._words(before), "--tests-for", "tests/test_x.py"]), gate
        box = session_tests.for_the_agent(inner, Manifest(validate={"test": gate}))
        rc, out = box.run(workspace=ws, command=f"{PYTEST} -q -n 4", timeout=120)
        assert rc == 4, (gate, out)
        refused = _printed_in_refusal(out)
        assert refused == [f"{before} --tests-for <file or module>"], (gate, refused)
        runnable = refused[0].replace("<file or module>", "tests/test_x.py")
        assert subprocess.run(["bash", "-n", "-c", runnable]).returncode == 0, (gate, runnable)
        assert (session_tests._words(runnable)
                == [*session_tests._words(before), "--tests-for", "tests/test_x.py"]), gate
    for gate in REFUSED_SHAPES:
        rendered = _printed_in_brief(project, gate)
        box = session_tests.for_the_agent(inner, Manifest(validate={"test": gate}))
        if box is inner:
            assert rendered == [], gate
            continue
        assert rendered == ["pytest --tests-for <file or module>"], (gate, rendered)
        runnable = rendered[0].replace("<file or module>", "tests/test_x.py")
        assert subprocess.run(["bash", "-n", "-c", runnable]).returncode == 0, (gate, runnable)
        rc, out = box.run(workspace=ws, command=f"{PYTEST} -q -n 4", timeout=120)
        assert rc == 4, (gate, out)
        refused = _printed_in_refusal(out)
        assert refused == ["pytest --tests-for <file or module>"], (gate, refused)
        runnable = refused[0].replace("<file or module>", "tests/test_x.py")
        assert subprocess.run(["bash", "-n", "-c", runnable]).returncode == 0, (gate, runnable)


def test_a_disagreement_between_the_two_word_readers_is_refused(monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(session_tests, "_spans", lambda command: [(0, 6)])
        assert session_tests.scoped_command("pytest -q -n 1") == ""
    with monkeypatch.context() as patch:
        patch.setattr(session_tests, "_words", lambda command: ["pytest"])
        assert session_tests.scoped_command("pytest -q -n 1") == ""


# ═══ the cap ════════════════════════════════════════════════════════════════════════════════════

TIME_IS_UP = ("import threading\n"
              "def _time_is_up():\n"
              "    timer, = (t for t in threading.enumerate() if isinstance(t, threading.Timer))\n"
              "    timer.function(*timer.args)\n")


def test_a_run_past_its_cap_is_ended_and_the_next_one_starts(session, tmp_path, monkeypatch):
    """Ended from inside a test, with pytest's capture on, which is where it finds the process. The
    test leaves a process behind, with its copy of the lock, until the next run tells it to go."""
    monkeypatch.setattr(session_tests, "SESSION_TEST_SECONDS", 4321)

    rc, out = session(f"{PYTEST} test_0.py; echo it exited $?; {PYTEST} -q test_next.py", {
        "test_0.py": f"{TIME_IS_UP}import os, time\ndef test_it():\n    if not os.fork():\n"
                     "        for _ in range(400):\n"
                     "            os.path.exists('go') or time.sleep(0.05)\n"
                     "        os._exit(0)\n    _time_is_up()\n",
        "test_next.py": "def test_it():\n    open('go', 'w').close()\n"})

    assert "it exited 124" in out and "ended at its cap of 4321 seconds" in out, out
    assert rc == 0 and "1 passed" in out, "the run that was ended still holds the session"


def test_a_run_past_its_cap_whose_stderr_reader_has_gone_is_ended_and_the_next_one_starts(
        session, monkeypatch):
    """`| true` leaves stderr a pipe nobody reads: the sentence cannot be written, and the run is
    ended, and its lock let go, all the same."""
    monkeypatch.setattr(session_tests, "SESSION_TEST_SECONDS", 4321)

    rc, out = session(f"( {PYTEST} test_0.py; echo $? > rc ) 2>&1 >out | true; sleep 0.2; "
                      f"cat rc; {PYTEST} -q test_next.py", {
        "test_0.py": f"{TIME_IS_UP}import os, time\ndef test_it():\n"
                     "    for _ in range(100):\n"
                     "        os.system('true | true')\n"
                     "    _time_is_up()\n",
        "test_next.py": "def test_it():\n    pass\n"})

    assert rc == 0 and out.splitlines()[0] == "124" and "1 passed" in out, out


def test_a_run_past_its_cap_whose_stderr_is_a_full_pipe_nobody_reads_is_ended(session, tmp_path):
    """stderr is a pipe filled to the brim, and the reader never reads: the sentence cannot be
    written, and the write must not hold the run up. It exits 124 all the same, and leaves the
    pipe waiting as it was for whoever else writes to it."""
    rc, out = session(
        f"python3 - <<'EOF'\n"
        "import os, subprocess, sys\n"
        "r, w = os.pipe()\n"
        "os.set_blocking(w, False)\n"
        "try:\n"
        "    while True:\n"
        "        os.write(w, b'x' * 4096)\n"
        "except BlockingIOError:\n"
        "    pass\n"
        "os.set_blocking(w, True)\n"
        f"done = subprocess.run({PYTEST!r} + ' test_0.py', shell=True, stderr=w, timeout=60)\n"
        "print('it exited', done.returncode, 'and the pipe waits:', os.get_blocking(w))\n"
        "EOF", {
        "test_0.py": f"{TIME_IS_UP}def test_it():\n    _time_is_up()\n"})

    assert "it exited 124 and the pipe waits: True" in out, out


def test_a_reader_that_is_only_behind_still_gets_the_last_sentence(monkeypatch):
    """The pipe is full, and its reader takes up again only once the guard waits for room: ordered
    by that event and not by the clock. While it waits the pipe is as it was for who else writes."""
    from beeverforge.orchestrator import session_guard

    waiting, during = threading.Event(), []

    class Poll:
        def __init__(self):
            self.real = select.poll()
            self.register = self.real.register

        def poll(self, most):
            during.append(os.get_blocking(w))
            waiting.set()
            assert most == 1000, "the guard itself never waits without a limit"
            return self.real.poll(None)  # …and here the reader's own pace ends the wait, no clock

    monkeypatch.setattr(session_guard, "select", SimpleNamespace(poll=Poll, POLLOUT=select.POLLOUT))
    r, w = os.pipe()
    os.set_blocking(w, False)
    try:
        while True:
            os.write(w, b"x" * 4096)
    except BlockingIOError:
        os.set_blocking(w, True)
    read = []

    def reader():
        waiting.wait(timeout=30)
        while b"the last sentence" not in b"".join(read[-2:]):
            read.append(os.read(r, 65536))

    behind = threading.Thread(target=reader, daemon=True)
    behind.start()
    session_guard._say(w, b"the last sentence")
    behind.join(timeout=30)
    assert not behind.is_alive() and os.get_blocking(w) and during == [True]
    os.close(r), os.close(w)


def test_a_run_that_is_killed_leaves_no_lock_with_a_child_it_forked(session):
    """The child left the process group and holds a copy of the descriptor. It polls for `go`, which
    the next run creates, so it is gone when the wait ends and nothing here sleeps on the clock."""
    rc, out = session(f"{PYTEST} test_0.py; {PYTEST} -q test_next.py", {
        "test_0.py": "import os, signal, time\ndef test_it():\n    if not os.fork():\n"
                     "        os.setsid()\n"
                     "        for _ in range(400):\n"
                     "            os.path.exists('go') or time.sleep(0.05)\n"
                     "        os._exit(0)\n"
                     "    os.kill(os.getpid(), signal.SIGKILL)\n",
        "test_next.py": "def test_it():\n    open('go', 'w').close()\n"})

    assert rc == 0 and "1 passed" in out, out


def test_a_run_past_its_cap_takes_its_workers_with_it(session, tmp_path, monkeypatch):
    """The worker is inside a test that never returns. `cat` ends when nobody holds the other end
    of its pipe, which is when the worker is gone: so the command itself is the wait."""
    monkeypatch.setattr(session_tests, "SESSION_TEST_SECONDS", 4321)
    rc, out = session(f"({PYTEST} -n 1 test_0.py; echo it exited $?) 2>&1 | cat", {
        "test_0.py": "import signal\ndef test_it():\n    while True:\n        signal.pause()\n",
        "conftest.py": f"{TIME_IS_UP}def pytest_runtest_logstart():\n    import os\n"
                       f"    if 'PYTEST_XDIST_WORKER' not in os.environ:\n        _time_is_up()\n"})

    assert rc == 0 and "it exited 124" in out and "cap of 4321 seconds" in out, out


def test_the_session_has_ten_minutes_and_the_timer_is_put_away(session):
    rc, out = session(f"{PYTEST} test_0.py", {
        "test_0.py": "import threading\ndef test_it():\n"
                     "    timer, = (t for t in threading.enumerate() if isinstance(t, threading.Timer))\n"
                     "    assert timer.interval == 600 and timer.daemon\n"})

    assert rc == 0, out


# ═══ what the agent is told ═════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("door", ["execute", "repair"])
@pytest.mark.parametrize("kind", sorted(HARNESSES))
def test_the_role_and_the_brief_name_the_scoped_command(repo, tmp_path, kind, door):
    manifest = Manifest(validate={"lint": "ruff check .", "suite": "pytest -q -n 1 -m 'not slow'"})

    prompt = prompt_handed(kind, door, manifest, repo, tmp_path)

    said = section(prompt)
    assert "`pytest -q -n 1 -m 'not slow' --tests-for <file or module>`" in said
    assert "The platform runs that itself, whole, when you have finished" in said
    assert "Do not run it here" in said and "run that command exactly" not in said
    assert "is ended after 10 minutes" in said
    role = prompt.replace(said, "")
    assert "(`--tests-for <file or module>`)" in role


@pytest.mark.parametrize("gate, general", [
    ("(cd api && pytest -q)", "pytest --tests-for <file or module>"),
    ("(cd api && /opt/venv/bin/python -m pytest -q)",
     "/opt/venv/bin/python -m pytest --tests-for <file or module>"),
    ("if true; then /opt/venv/bin/python -m pytest -q; fi",
     "pytest --tests-for <file or module>")])
def test_a_gate_the_scoped_command_cannot_extend_is_given_in_general_form(
        repo, gate, general):
    manifest = Manifest(validate={"test": gate})

    how = session_tests.how_to_test(manifest)
    said = section(ticket_brief(build_context(manifest, repo, TICKET)))

    assert how.scoped == [] and how.general == [general]
    assert f"`{general}`" in said
    assert "the project's other options are not in it" in said
    assert "Do not run it here" in said
    assert f"{gate} --tests-for" not in said


def test_a_refusal_names_the_general_form_for_a_gate_it_cannot_extend(session, tmp_path):
    gate = "(cd api && /opt/venv/bin/python -m pytest -q)"
    general = "/opt/venv/bin/python -m pytest --tests-for <file or module>"

    rc, out = session(f"{PYTEST} -q -n 4", gate=gate)

    assert rc == 4 and _started(tmp_path) == [], out
    assert "the whole suite is not run in this session" in out
    assert f"\n  {general}\n" in out
    assert "the project's other options are not in it" in out

