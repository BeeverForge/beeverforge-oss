"""#639 — the test runs an agent starts in its own session are no larger than the project's gate.

WHAT HAPPENED. On a box of 2 CPUs and 3.6 GiB an executor had three suites running at once, 20
pytest-xdist workers between them, over a project whose own gate runs one. The kernel killed 4 in
an hour. The gates were bounded; what the agent typed into its own shell was not, and nothing in
its brief said which command the box can hold.

WHAT IS HELD HERE. The brief is BUILT, by each shipped harness row, and read where the harness is
handed it. The bound is held by running the real pytest with the real pytest-xdist, on a small
project, through the box the real runner hands its agent: each worker that starts leaves a file.
"""
# ruff: noqa: F811 — `repo` and `project` are fixtures, imported by the names the tests ask for

from __future__ import annotations

import fcntl
import inspect
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from beeverforge.adapters.agent.base import ticket_brief
from beeverforge.adapters.agent.registry import HARNESSES
from beeverforge.adapters.agent.roles import role_prompt
from beeverforge.adapters.sandbox.container import ContainerSandbox
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.contracts import AgentRunResult, Component, Manifest
from beeverforge.orchestrator import session_tests
from beeverforge.orchestrator.context import build_context
from tests.a_session_in_a_box import (
    FOCUSED,
    HEADING,
    ONE_WORKER,
    PYTEST,
    TICKET,
    Types,
    TypesAndTakesInstruction,
    job_where_the_agent_types,
    project,  # noqa: F401 — the fixture: a small pytest project on `main`
    prompt_handed,
    section,
)
from tests.test_walking_skeleton import (
    _git,
    repo,  # noqa: F401 — the fixture `project` is built on
)

# ═══ what the agent is told ═════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("door", ["execute", "repair"])
@pytest.mark.parametrize("kind", sorted(HARNESSES))
def test_the_brief_names_the_projects_test_command_and_one_run_at_a_time(
        repo, tmp_path, kind, door):
    manifest = Manifest(validate={"lint": "ruff check .", "suite": "pytest -q -n 1 -m 'not slow'"})

    said = section(prompt_handed(kind, door, manifest, repo, tmp_path))

    assert "`suite: pytest -q -n 1 -m 'not slow'`" in said
    assert "ruff" not in said, "a gate that runs no test is offered as the test command"
    assert "name the test files your change touches" in said
    assert "Run one test command at a time" in said
    assert "at most 1 test worker(s)" in said


def test_a_gate_with_no_number_is_told_the_box_reads_the_configuration_for_it(repo):
    """The box gives the number in the project's pytest configuration (below), or 1: the brief
    cannot read that file, and says what the box does and not a number it may not give."""
    said = section(ticket_brief(build_context(
        Manifest(validate={"test": "pytest -q"}), repo, TICKET)))

    assert "at most the number of test workers the project's own pytest configuration gives" in said
    assert "or one where it gives none" in said and "1 test worker(s)" not in said


def test_a_project_whose_tests_are_not_pytest_is_told_the_same_and_promised_no_bound(
        repo):
    said = section(ticket_brief(build_context(
        Manifest(validate={"test": "npm test"}), repo, TICKET)))

    assert "`test: npm test`" in said and "Run one test command at a time" in said
    assert "run focused tests: name the test files your change touches" in said
    assert "pytest" not in said and "worker(s)" not in said


def test_a_project_with_no_gate_that_runs_tests_is_told_nothing(repo):
    prompt = ticket_brief(build_context(Manifest(validate={"lint": "ruff check ."}), repo, TICKET))

    assert HEADING not in prompt


def test_the_executors_role_sends_it_to_that_section():
    assert HEADING in role_prompt("executor")


# ═══ what the box lets it start ═════════════════════════════════════════════════════════════════

def test_a_pytest_xdist_without_maxprocesses_is_still_held_to_the_bound(monkeypatch):
    """xdist before 1.24.0 has no --maxprocesses option; its -n count is capped directly."""
    from types import SimpleNamespace

    from beeverforge.orchestrator import session_guard

    monkeypatch.setenv(session_guard.WORKERS, "2")
    monkeypatch.setattr(session_guard, "_said", [])
    option = SimpleNamespace(numprocesses=8, tx=[])

    session_guard._bound_the_workers(SimpleNamespace(option=option))

    assert option.numprocesses == 2
    assert "at most 2 test worker(s)" in session_guard._said[0]


@pytest.mark.parametrize("asked", [
    "-n 8", "-n auto", "-n logical", "--numprocesses=8 --maxprocesses=8",
    "--dist load --tx 8*popen", "--dist load --tx 3*3*popen",
    "--dist load --tx popen --tx popen --tx popen", "ADDOPTS"])
def test_no_flag_starts_more_workers_than_the_projects_gate(project, tmp_path, asked):
    command = (f"PYTEST_ADDOPTS='-n 8' {FOCUSED}" if asked == "ADDOPTS" else
               f"{FOCUSED} {asked}")

    agent = job_where_the_agent_types(project, tmp_path, command)

    assert agent.workers == ["gw0"], agent.out
    assert agent.rc == 0 and "4 passed" in agent.out, agent.out
    assert "at most 1 test worker(s) run here" in agent.out


@pytest.mark.parametrize("door", ["repair", "continue_execute", "recover"])
@pytest.mark.parametrize("agent", [Types, TypesAndTakesInstruction])
def test_every_coding_pass_is_held_to_it(project, tmp_path, door, agent):
    ran = job_where_the_agent_types(project, tmp_path, f"{FOCUSED} -n 8", door=door,
                                    agent=agent)

    assert ran.workers == ["gw0"], ran.out


def test_the_planners_session_is_held_to_it(project, tmp_path):
    class Plans(Types):
        def plan(self, *, sandbox, workspace, context):
            self.planned = sandbox.run(workspace=workspace, command=self._command, timeout=120)
            self.planned_workers = sorted(p.name for p in self._seen.iterdir()
                                          if p.name != "main")
            for left in self._seen.iterdir():
                left.unlink()
            return AgentRunResult(ok=True, summary="planned")

    agent = job_where_the_agent_types(project, tmp_path, f"{FOCUSED} -n 2",
                                      planner_stage=True, agent=Plans)

    assert agent.planned_workers == ["gw0"], agent.planned[1]


def test_a_run_within_the_bound_is_left_as_it_was_asked(project, tmp_path):
    agent = job_where_the_agent_types(project, tmp_path, f"{FOCUSED} -n 2",
                                      gate=f"{PYTEST} -q -n 3")

    assert agent.workers == ["gw0", "gw1"] and "worker(s) run here" not in agent.out


def test_a_gate_with_no_number_takes_the_one_the_project_configured(project, tmp_path):
    (project / "pytest.ini").write_text("[pytest]\naddopts = -n 2\n")
    _git(["add", "-A"], project)
    _git(["commit", "-m", "two workers"], project)
    _git(["push", "origin", "main"], project)

    agent = job_where_the_agent_types(project, tmp_path, f"{FOCUSED} -n 8", gate=f"{PYTEST} -q")

    assert agent.workers == ["gw0", "gw1"], agent.out


@pytest.mark.parametrize("how", ["edits", "names"])
def test_a_pytest_configuration_the_agent_writes_or_names_does_not_raise_the_bound(
        project, tmp_path, how):
    """The number the box holds a run to is read on the host from the base checkout, so the
    configuration in the agent's own tree and the file it names with `-c` do not raise it."""
    class WritesAConfiguration(Types):
        def execute(self, *, sandbox, workspace, context):
            (workspace.path / "mine.ini").write_text("[pytest]\naddopts = -n 3\n")
            if how == "edits":
                (workspace.path / "pytest.ini").write_text("[pytest]\naddopts = -n 3\n")
            return super().execute(sandbox=sandbox, workspace=workspace, context=context)

    command = f"{FOCUSED} -c mine.ini" if how == "names" else FOCUSED
    agent = job_where_the_agent_types(project, tmp_path, command, gate=f"{PYTEST} -q",
                                      agent=WritesAConfiguration)

    assert agent.workers == ["gw0"], agent.out
    assert "at most 1 test worker(s) run here" in agent.out


def test_a_gate_with_no_number_anywhere_is_one_process_and_so_is_the_agents_run(
        project, tmp_path):
    agent = job_where_the_agent_types(project, tmp_path, f"{FOCUSED} -n 8", gate=f"{PYTEST} -q")

    assert agent.workers == ["gw0"], agent.out


def test_the_projects_gate_runs_in_the_box_as_it_is(project, tmp_path):
    """The guard is the agent's. A gate that loaded it would take the agent's bound for its own."""
    job_where_the_agent_types(project, tmp_path, "true", gate=f"{PYTEST} -q -n 2")

    seen = {p.name: p.read_text() for p in (tmp_path / "seen").iterdir()}
    assert seen == {"main": "none", "gw0": "none", "gw1": "none"}


def test_a_second_run_is_refused_while_one_runs_and_a_run_inside_a_run_is_not(
        project, tmp_path):
    """Two runs at once, with no clock: the first run's own test starts the second. Started as a
    stranger (the mark of the run it is in removed) it is another run of the session; started as it
    is, it is the first run's own business (a project that tests its pytest plugin does this)."""
    (project / "test_0.py").write_text(
        "import os, subprocess, sys\n"
        "def _start(**env):\n"
        "    return subprocess.run([sys.executable, '-m', 'pytest', '-q', 'test_1.py'],\n"
        "                          capture_output=True, text=True, env=env)\n"
        "def test_it():\n"
        "    inside = dict(os.environ)\n"
        "    stranger = {k: v for k, v in inside.items() if k != 'BEEVERFORGE_TEST_RUN'}\n"
        "    if 'BEEVERFORGE_TEST_RUN' not in inside:\n"
        "        return  # the gate's run: no guard\n"
        "    second = _start(**stranger)\n"
        "    assert second.returncode == 4, second\n"
        "    assert 'another test run of this session has not ended' in second.stderr\n"
        "    assert _start(**inside).returncode == 0\n"
        "    open(os.path.join(os.environ['SEEN'], 'asked'), 'w').close()\n")
    _git(["add", "-A"], project)
    _git(["commit", "-m", "a run in a run"], project)
    _git(["push", "origin", "main"], project)

    # …and the next run of the same session, once the first has ended, is not refused
    agent = job_where_the_agent_types(project, tmp_path, f"{FOCUSED} && {PYTEST} test_1.py")

    assert agent.rc == 0 and "4 passed" in agent.out and "1 passed" in agent.out, agent.out
    assert agent.workers == ["asked"], "the test that starts the second run did not get to it"


def test_a_process_that_runs_pytest_twice_is_let_to(project, tmp_path):
    """One after the other, in one process that does not end between them: a watcher, a script."""
    once = "pytest.main(['-q', '-p', 'no:cacheprovider', 'test_1.py'])"

    agent = job_where_the_agent_types(
        project, tmp_path, f'{sys.executable} -c "import pytest, sys; sys.exit({once} or {once})"')

    assert agent.rc == 0 and agent.out.count("1 passed") == 2, agent.out


def test_asking_pytest_what_it_has_is_not_a_run(project, tmp_path):
    """`--collect-only` starts no test, so a running suite does not refuse it."""
    box = session_tests.for_the_agent(WorktreeSandbox(root=tmp_path / "wt"), ONE_WORKER)
    ws = box.prepare(repo_path=project, base_branch="main", branch="b")
    _, where = box.run(workspace=ws, command='printf "%s" "${PYTHONPATH%%:*}"', timeout=60)
    with open(Path(where) / f"{session_tests.GUARD}.py") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        listed = box.run(workspace=ws, command=f"{PYTEST} --collect-only -q", timeout=60)
        ran = box.run(workspace=ws, command=FOCUSED, timeout=60)

    assert listed[0] == 0 and "4 tests collected" in listed[1], listed
    assert ran[0] == 4 and "has not ended" in ran[1], ran


def test_the_guard_is_never_part_of_the_change(project, tmp_path):
    box = session_tests.for_the_agent(WorktreeSandbox(root=tmp_path / "wt"), ONE_WORKER)
    ws = box.prepare(repo_path=project, base_branch="main", branch="b")

    rc, out = box.run(workspace=ws, command=f"{FOCUSED} -q && git status --porcelain", timeout=60)

    assert rc == 0 and session_tests.GUARD not in out, out


# ═══ the box's run spec ═════════════════════════════════════════════════════════════════════════

def test_the_containers_command_carries_the_bound(monkeypatch):
    """What `docker exec` is handed, built by the real container box: the exports travel with the
    agent's command, and so reach every process it starts in the box."""
    argv: list[list[str]] = []
    real = subprocess.Popen

    def instead_of_docker(args, **kwargs):
        argv.append(list(args))
        return real(["sh", "-c", "echo /work/.git/beeverforge-session"], **kwargs)

    monkeypatch.setattr(subprocess, "Popen", instead_of_docker)
    inner = ContainerSandbox(image="img")
    inner._container = "beeverforge-fixture-1"  # as prepare() would leave it
    box = session_tests.for_the_agent(inner, ONE_WORKER)

    box.run(workspace=None, command="the-harness --go", timeout=60)
    box.run(workspace=None, command="the-harness --again", timeout=60)

    staged, first, second = argv
    assert "beeverforge_session_guard.py" in staged[-1]
    exports, typed = first[-1].rsplit("; ", 1)
    assert typed == "the-harness --go"
    assert exports.startswith(
        'export PYTHONPATH=/work/.git/beeverforge-session"${PYTHONPATH:+:$PYTHONPATH}" '
        'PYTEST_PLUGINS=beeverforge_session_guard"${PYTEST_PLUGINS:+,$PYTEST_PLUGINS}" ')
    assert "BEEVERFORGE_TEST_WORKERS=1" in exports.split()
    assert second[-1].endswith("; the-harness --again"), "the guard is staged once a pass"


class _NoGitDirectory(WorktreeSandbox):
    """A real box in which the guard cannot be staged."""

    def run(self, *, workspace, command, timeout, on_output=None):
        if "rev-parse --absolute-git-dir" in command:
            return 128, "fatal: not a git repository"
        return super().run(workspace=workspace, command=command, timeout=timeout,
                           on_output=on_output)


def test_a_box_that_cannot_hold_the_guard_runs_the_pass_and_says_so(project, tmp_path, caplog):
    agent = job_where_the_agent_types(project, tmp_path, f"{FOCUSED} -n 2",
                                      sandbox=_NoGitDirectory(root=tmp_path / "wt"))

    assert agent.rc == 0 and agent.workers == ["gw0", "gw1"], agent.out
    assert "BEEVERFORGE_SESSION_UNGUARDED" in caplog.text


# ═══ which projects, and which number ═══════════════════════════════════════════════════════════

@pytest.mark.parametrize("gates", [
    {"test": "npm test"}, {"lint": "ruff check ."}, {"test": "make test"},
    {"test": "PYTHONPATH=src pytest -q"}, {}])
def test_a_project_the_guard_does_not_fit_gets_the_box_as_it_is(gates):
    box = object()

    assert session_tests.for_the_agent(box, Manifest(validate=gates)) is box


def test_a_harness_finds_every_capability_of_the_box_through_the_guard(tmp_path):
    inner = WorktreeSandbox(root=tmp_path)
    box = session_tests.for_the_agent(inner, Manifest(validate={"test": "pytest"}))

    box.stop = "a stop"

    assert inner.stop == "a stop" and box.stop == "a stop"
    assert inspect.signature(box.run) == inspect.signature(inner.run)
    assert box.stage_input == inner.stage_input
    assert not hasattr(box, "no_such_capability")


@pytest.mark.parametrize("commands, workers", [
    (["pytest -q -n 1"], "1"), (["pytest -n4"], "4"), (["python -m pytest --numprocesses=3"], "3"),
    (["pytest -n auto"], "auto"), (["pytest -n logical"], "auto"), (["pytest -q"], ""),
    (["pytest -n 4", "pytest -n 2 tests/api"], "2"), (["pytest -n auto", "pytest -n 2"], "2"),
    (["cd api && pytest -q -n 3 && other -n 1"], "3"), (["pytest -m 'not slow -n 9' -n 5"], "5"),
    (["pytest -q \\\n  -n 2"], "2"), (["pytest -n 0"], ""), (["pytest 'unclosed -n 2"], "")])
def test_the_bound_is_the_smallest_number_the_gates_declare(commands, workers):
    assert session_tests.workers_declared(commands) == workers


def test_a_components_own_test_gate_counts():
    manifest = Manifest(components={"api": Component(path="api", stack="python", validate={
        "test": "cd api && pytest -n 2"})})

    assert session_tests.how_to_test(manifest).commands == ["test: cd api && pytest -n 2"]
    assert session_tests.how_to_test(manifest).workers == "2"


# ═══ a project whose conftest clears BEEVERFORGE_* ══════════════════════════════════════════════

#: A project that isolates its tests from the operator's environment, as this repository does: every
#: BEEVERFORGE_* variable is gone once pytest has configured, the run's own mark among them.
CLEARS_THE_VARIABLES = '''
import os, pathlib
def pytest_configure(config):
    for name in [n for n in os.environ if n.startswith("BEEVERFORGE_")]:
        del os.environ[name]
    name = getattr(config, "workerinput", {}).get("workerid", "main")
    pathlib.Path(os.environ["SEEN"], name).write_text("seen")
'''


def _commit(project, what: str) -> None:
    _git(["add", "-A"], project)
    _git(["commit", "-m", what], project)
    _git(["push", "origin", "main"], project)


def test_workers_of_a_project_whose_conftest_clears_the_variables_are_not_refused(
        project, tmp_path):
    (project / "conftest.py").write_text(CLEARS_THE_VARIABLES)
    _commit(project, "a conftest that clears the variables")

    agent = job_where_the_agent_types(project, tmp_path, f"{FOCUSED} -n 2",
                                      gate=f"{PYTEST} -q -n 2")

    assert agent.rc == 0 and agent.workers == ["gw0", "gw1"], agent.out
    assert "has not ended" not in agent.out, agent.out


def test_a_test_that_runs_pytest_itself_is_not_refused_when_the_conftest_clears_the_variables(
        project, tmp_path):
    """The inner run starts from an environment the conftest has emptied: it is still inside the
    run that holds the lock, and it is still bounded by the cap."""
    (project / "conftest.py").write_text(CLEARS_THE_VARIABLES)
    (project / "test_0.py").write_text(
        "import os, subprocess, sys\n"
        "def test_it():\n"
        "    done = subprocess.run([sys.executable, '-m', 'pytest', '-q', 'test_1.py'],\n"
        "                          capture_output=True, text=True)\n"
        "    assert done.returncode == 0, done.stdout + done.stderr\n"
        "    assert 'has not ended' not in done.stderr\n")
    _commit(project, "a test that runs pytest")

    agent = job_where_the_agent_types(project, tmp_path, f"{FOCUSED} test_0.py")

    assert agent.rc == 0 and "1 passed" in agent.out, agent.out


#: Starts the command it is given, writes that one's number down, and waits for it.
STARTS_ANOTHER = ("import subprocess, sys; run = subprocess.Popen(sys.argv[2:]); "
                  "open(sys.argv[1], 'w').write(str(run.pid)); sys.exit(run.wait())")


@pytest.mark.parametrize("between", [False, True], ids=["its-child", "its-childs-child"])
def test_the_inner_run_of_such_a_project_is_still_inside_the_run_the_cap_ends(
        project, tmp_path, between):
    """A test starts a pytest that never ends, in a project whose conftest cleared the variables,
    and has the cap fire by what its timer calls, so no test waits for the clock. It fires once the
    inner pytest says it is in its own test: it was let in, not refused. The inner pytest is the
    process the test started, or one that process started, as under a worker, and it must be gone
    when the run is."""
    pid_file = str(tmp_path / "inner-pid")
    (project / "conftest.py").write_text(CLEARS_THE_VARIABLES)
    (project / "test_hang.py").write_text(
        "import os, time\n"
        "def test_hang():\n"
        "    if not os.environ.get('HANG'):  # the gate's run, after the agent's: nothing to wait for\n"
        "        return\n"
        "    print('in the inner test', flush=True)\n"
        "    time.sleep(60)\n")
    (project / "test_0.py").write_text(
        "import os, subprocess, sys, threading\n"
        "def test_it():\n"
        "    if not os.environ.get('HANG'):  # the gate's run, after the agent's: nothing to end\n"
        "        return\n"
        "    run = [sys.executable, '-m', 'pytest', '-q', '-s', 'test_hang.py']\n"
        f"    if {between}:\n"
        f"        run = [sys.executable, '-c', {STARTS_ANOTHER!r}, {pid_file!r}, *run]\n"
        "    inner = subprocess.Popen(run, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)\n"
        f"    if not {between}:\n"
        f"        open({pid_file!r}, 'w').write(str(inner.pid))\n"
        "    said = []\n"
        "    for line in inner.stdout:  # ends at the line, or when the inner run does\n"
        "        said.append(line)\n"
        "        if 'in the inner test' in line:\n"
        "            break\n"
        "    else:\n"
        "        raise AssertionError('the inner run was not let in: ' + ''.join(said))\n"
        "    timer, = (t for t in threading.enumerate() if isinstance(t, threading.Timer))\n"
        "    timer.function(*timer.args)\n"
        "    inner.wait(timeout=100)\n")
    _commit(project, "a test that runs a pytest that does not end")

    agent = job_where_the_agent_types(project, tmp_path, f"HANG=1 {FOCUSED} test_0.py")

    assert "ended at its cap of" in agent.out, agent.out
    assert "has not ended" not in agent.out, agent.out
    pid = int(Path(pid_file).read_text())
    for _ in range(100):
        try:  # a process the kernel keeps only for its parent to collect (state Z) has ended
            state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        except OSError:
            break
        if state == "Z":
            break
        time.sleep(0.1)
    else:
        os.kill(pid, 9)
        pytest.fail("the inner run outlived the run the cap ended")


def test_a_test_in_a_worker_that_runs_pytest_is_not_refused_when_the_conftest_clears_them(
        project, tmp_path):
    (project / "conftest.py").write_text(CLEARS_THE_VARIABLES)
    (project / "test_0.py").write_text(
        "import os, subprocess, sys\n"
        "def test_it():\n"
        "    done = subprocess.run([sys.executable, '-m', 'pytest', '-q', 'test_1.py'],\n"
        "                          capture_output=True, text=True)\n"
        "    assert done.returncode == 0, done.stdout + done.stderr\n"
        "    assert 'has not ended' not in done.stderr\n")
    _commit(project, "a test that runs pytest, in a worker")

    agent = job_where_the_agent_types(project, tmp_path, f"{FOCUSED} -n 2 test_0.py")

    assert agent.rc == 0 and "1 passed" in agent.out, agent.out
    assert "has not ended" not in agent.out, agent.out


def test_a_worker_yields_without_taking_the_lock(tmp_path, monkeypatch):
    """The test holds the lock itself, so a lock attempt would show as a refusal."""
    from types import SimpleNamespace

    from beeverforge.orchestrator import session_guard

    for name in [n for n in os.environ if n.startswith("BEEVERFORGE_")]:
        monkeypatch.delenv(name)
    config = SimpleNamespace(workerinput={"workerid": "gw0"}, option=SimpleNamespace(
        tests_for=[], file_or_dir=[], keyword=""))
    with open(session_guard.__file__) as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        run = session_guard.pytest_cmdline_main(config)
        next(run)  # yields at once: no refusal, no whole-suite complaint
        with pytest.raises(StopIteration):
            next(run)


def test_a_run_a_test_starts_without_the_mark_is_refused_as_a_separate_run_and_told_the_remedy(monkeypatch):
    from beeverforge.orchestrator import session_guard

    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw0")
    with open(session_guard.__file__) as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        with pytest.raises(pytest.UsageError) as seen:
            session_guard._the_only_run()

    assert "separate run started inside a run" in str(seen.value)
    assert "BEEVERFORGE_TEST_RUN" in str(seen.value)
    assert "another test run" not in str(seen.value)


def test_a_separate_pytest_started_in_a_worker_without_the_mark_is_told_what_it_is(
        project, tmp_path):
    """The refusal a worker's own child gets: it is not a worker, and `run the tests again` would
    be refused the same way. It is told what it is, and the remedy it names is the one that works."""
    (project / "test_0.py").write_text(
        "import os, subprocess, sys\n"
        "def _start(env):\n"
        "    return subprocess.run([sys.executable, '-m', 'pytest', '-q', 'test_1.py'],\n"
        "                          capture_output=True, text=True, env=env)\n"
        "def test_it():\n"
        "    inside = dict(os.environ)\n"
        "    if 'BEEVERFORGE_TEST_RUN' not in inside:\n"
        "        return  # the gate's run: no guard\n"
        "    assert 'PYTEST_XDIST_WORKER' in inside\n"
        "    stranger = {k: v for k, v in inside.items() if k != 'BEEVERFORGE_TEST_RUN'}\n"
        "    refused = _start(stranger)\n"
        "    assert refused.returncode == 4, refused\n"
        "    assert 'separate run started inside a run' in refused.stderr, refused.stderr\n"
        "    assert 'BEEVERFORGE_TEST_RUN' in refused.stderr\n"
        "    assert 'worker of the run' not in refused.stderr\n"
        "    assert _start(inside).returncode == 0  # the remedy it names\n"
        "    open(os.path.join(os.environ['SEEN'], 'asked'), 'w').close()\n")
    _commit(project, "a separate pytest in a worker")

    agent = job_where_the_agent_types(project, tmp_path, f"{FOCUSED} -n 2 test_0.py")

    assert agent.rc == 0, agent.out
    assert "asked" in agent.workers, "the test that starts the separate pytest did not get to it"


def test_a_child_that_closes_its_descriptors_and_opens_its_own_keeps_it_over_a_fork(
        project, tmp_path):
    """The hook that points the lock's descriptor at /dev/null runs at every fork. The child closes
    what it inherited, opens a file on the same number, and forks again: the file is still its own."""
    (project / "test_0.py").write_text(
        "import os, sys\n"
        "def test_it():\n"
        "    if 'BEEVERFORGE_TEST_RUN' not in os.environ:\n"
        "        return  # the gate's run: no guard\n"
        "    pid = os.fork()\n"
        "    if pid == 0:\n"
        "        code = 1\n"
        "        try:\n"
        "            os.closerange(3, 1024)\n"
        f"            fd = os.open({str(tmp_path / 'own')!r}, os.O_WRONLY | os.O_CREAT)\n"
        "            own = os.fstat(fd).st_ino\n"
        "            mine = [fd] + [os.dup(fd) for _ in range(200)]  # the lock's number is among them\n"
        "            grand = os.fork()\n"
        "            if grand == 0:  # forked again: its copy of the file is still the file\n"
        "                os._exit(0 if all(os.fstat(m).st_ino == own for m in mine) else 1)\n"
        "            code = 0 if os.waitpid(grand, 0)[1] == 0 else 2\n"
        "            os.write(fd, b'mine')\n"
        "        finally:\n"
        "            os._exit(code)\n"
        "    assert os.waitpid(pid, 0)[1] == 0\n")
    _commit(project, "a child that opens its own descriptor")

    agent = job_where_the_agent_types(project, tmp_path, f"{FOCUSED} test_0.py")

    assert agent.rc == 0 and "1 passed" in agent.out, agent.out
    assert (tmp_path / "own").read_text() == "mine"


def test_a_lock_that_is_only_closed_is_still_held_by_a_copy_of_it(tmp_path):
    """The lock is let go by name: a process that holds a copy of the descriptor does not keep it."""
    from beeverforge.orchestrator import session_guard

    # a file of its own: other tests here lock the guard's, and may run beside this one
    lock = tmp_path / "lock"
    lock.touch()
    held = open(lock)
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    copy = os.dup(held.fileno())
    try:
        session_guard._let_go(held)
        with open(lock) as other:
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)  # raises if the lock is still held
            fcntl.flock(other, fcntl.LOCK_UN)
    finally:
        os.close(copy)
