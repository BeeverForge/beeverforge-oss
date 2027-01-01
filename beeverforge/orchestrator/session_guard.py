"""A pytest plugin: what an agent's own test runs may take of the box (#639, #1125).

IT RUNS IN THE BOX, UNDER THE PROJECT'S OWN PYTEST. `session_tests.GuardedBox` copies this file
there and names it in `PYTEST_PLUGINS`, so every pytest an agent's shell starts loads it, whatever
the command is called (`pytest`, `python -m pytest`, `.venv/bin/pytest`). So it imports the
standard library and pytest only, and nothing newer than Python 3.8.

MEASURED (2026-11-21, a box of 2 CPUs and 3.6 GiB): an executor had three suites running at once,
20 workers between them, over a project whose own gate runs one worker. The kernel killed 4 of them
in an hour and the host stopped answering. The gate itself passed. And whole suites started in a
session, which the gate runs again anyway, were what its time ran out on. Four limits follow:

- AT MOST THE PROJECT'S OWN NUMBER OF WORKERS, whatever `-n` asks. The number is read after the
  command line is parsed and before pytest-xdist reads it, so no flag of either raises it.
- ONE RUN AT A TIME in a session. A second one is refused.
- NO RUN OF THE WHOLE SUITE. One that names no test file, no node ID and no `-k` is refused before
  it collects anything, with the command to use instead: the project's own, with `--tests-for`.
- NO RUN PAST A FIXED TIME. It is ended there, by the process itself, whatever started it.

`--tests-for <file or module>` is this plugin's own option: it runs the test files that cover a
file (`scoped_tests.py`, copied beside this one). No run of the session is failed by a coverage
floor: the floor is the whole suite's, and the gate holds it.
"""

from __future__ import annotations

import os
import select
import signal
import sys
import threading

import pytest

#: The most workers a run may start: a number, `auto`, or "" when the project's configuration names
#: none — the host reads it from the base checkout, never from the tree this run reads — else 1,
#: which is what a pytest without `-n` is.
WORKERS = "BEEVERFORGE_TEST_WORKERS"
#: Set by a run for what it starts: a pytest-xdist worker, or a test that runs pytest itself. Both
#: are inside a run that is already bounded, so the guard leaves them alone.
RUNNING = "BEEVERFORGE_TEST_RUN"

#: The command a refused run is told to use, as the agent can type it.
SCOPED = "BEEVERFORGE_TEST_SCOPED"
#: The seconds a run may last.
CAP = "BEEVERFORGE_TEST_SECONDS"
#: How a run that was ended at its cap exits: the code `timeout(1)` uses.
ENDED = 124

#: What pytest answers without running a test.
_RUNS_NOTHING = ("help", "version", "markers", "showfixtures", "show_fixtures_per_test",
                 "cacheshow", "collectonly")

_said: list[str] = []
#: The mark of the run this process holds, while it holds one.
_holding: list[str] = []
#: The lock a fork must let go of: one entry, set once the fork hook is registered.
_forks: list = []


def _most_workers(config) -> int:
    declared = os.environ.get(WORKERS, "")
    if declared in ("auto", "logical"):
        return max(1, config.hook.pytest_xdist_auto_num_workers(config=config))
    return max(1, int(declared)) if declared.isdigit() else 1


def _tx_workers(spec: str, most: int) -> list[str]:
    """The worker specifications one `--tx` asks for: a leading `N*` repeats its rest N times, and
    a multiplier inside the rest is counted too, because xdist expands whatever it is left with."""
    times, star, rest = spec.partition("*")
    if not star or not times.isdigit():
        return [spec]
    repeated = _tx_workers(rest, most) if "*" in rest else [rest]
    if not repeated or not int(times):
        return []
    out: list[str] = []
    for _ in range(min(int(times), most + 1)):
        out += repeated
        if len(out) > most:
            break
    return out[:most + 1]


def _the_tx_specs(specs, most: int) -> tuple[list[str], bool]:
    """The specs xdist will start, at most `most` of them, and whether more were asked for."""
    asked: list[str] = []
    for spec in specs:
        asked += _tx_workers(str(spec), most)
        if len(asked) > most:
            break
    return asked[:most], len(asked) > most


def _bound_the_workers(config) -> None:
    option = config.option
    if not hasattr(option, "numprocesses"):
        return  # no pytest-xdist here: a run is one process already
    most = _most_workers(config)
    if option.numprocesses:
        asked = option.numprocesses
        if hasattr(option, "maxprocesses"):
            option.maxprocesses = min(option.maxprocesses or most, most)
        else:
            # xdist before 1.24.0 has no --maxprocesses: its -n is the number it starts
            option.numprocesses = min(asked, most)
        cut = not isinstance(asked, int) or asked > most
    else:
        option.tx, cut = _the_tx_specs(option.tx or [], most)  # `--tx 8*popen`: no `-n`
    if cut:
        _said.append(f"beeverforge: at most {most} test worker(s) run here, as in this project's "
                     f"own test command, whatever the command line asks for")


def pytest_addoption(parser):
    parser.addoption("--tests-for", action="append", default=[], metavar="FILE_OR_MODULE",
                     help="run the test files that import this file or module, or are named for it")


def _choose_the_tests(config) -> None:
    """`--tests-for`: the tests that cover the files named are what this run collects, with the
    test files and node IDs it names itself. A folder on the command line is where they are looked
    for: the project's own command may name one (`pytest tests/unit`)."""
    import beeverforge_scoped_tests as scoped

    root, here = str(config.rootpath), os.getcwd()
    asked: list[str] = []
    for name in config.option.tests_for:
        beside = os.path.relpath(os.path.join(here, name), root)
        found = scoped.files_named(root, beside) or scoped.files_named(root, name)
        if not found:
            raise pytest.UsageError(f"beeverforge: --tests-for {name}: there is no such file or "
                                    f"module under {root}")
        asked += found
    covering = scoped.select(root, asked)
    named = [a for a in config.option.file_or_dir if not os.path.isdir(a)]
    folders = [os.path.abspath(a) for a in config.option.file_or_dir if os.path.isdir(a)]
    chosen = [p for p in (os.path.join(root, c) for c in covering or [])
              if not folders or any(p.startswith(f + os.sep) for f in folders)]
    if not chosen and not named:
        raise pytest.UsageError(
            f"beeverforge: no test file is known to cover {', '.join(asked)}: none imports it or "
            f"is named for it. Name the test files to run instead.")
    config.args = named + chosen


def _selects(config) -> bool:
    """Whether the command line says which tests. A folder does not, and nor does a `-m`: the whole
    suite is both."""
    return bool(config.option.tests_for or (config.option.keyword or "").strip()
                or any("::" in a or os.path.isfile(a) for a in config.option.file_or_dir))


def _drop_the_coverage_floor(config) -> None:
    """The floor is for the whole suite, and this run is some of it: under a `--cov-fail-under`
    or a `fail_under` of the project's configuration its passing tests read as a failure."""
    coverage = config.pluginmanager.getplugin("_cov")  # pytest-cov's, where it is in the run
    if coverage is not None:
        coverage.options.cov_fail_under = 0


def _descendants() -> list[int]:
    """Every process this one started and still has, from the process table: a test's own pytest
    is one, and ending only this process would leave it running past the cap."""
    children: dict[int, list[int]] = {}
    try:
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            try:
                with open(f"/proc/{entry}/stat") as stat:
                    parent = int(stat.read().rsplit(")", 1)[1].split()[1])
            except (OSError, ValueError, IndexError):
                continue  # gone while read, or not readable: not ours to end
            children.setdefault(parent, []).append(int(entry))
    except OSError:
        return []  # no process table here: the process ends alone, as it did
    found, queue = [], [os.getpid()]
    while queue:
        for child in children.get(queue.pop(), []):
            found.append(child)
            queue.append(child)
    return found


def _say(stderr: int, words: bytes) -> None:
    """Write the last sentence. A pipe that is full has a second for its reader to catch up; one
    nobody reads does not hold the run up. The setting belongs to the open file, which others write
    to as well: it is changed for the write alone, after the wait, and put back."""
    room = select.poll()
    room.register(stderr, select.POLLOUT)
    room.poll(1000)
    waits = os.get_blocking(stderr)
    os.set_blocking(stderr, False)
    try:
        os.write(stderr, words)
    finally:
        os.set_blocking(stderr, waits)


def _end(held, seconds: float, stderr: int) -> None:
    """This run has had its time. By the process on itself: the main thread may be inside a test
    that never returns, so nothing can be asked of it. Its workers end by themselves when it is
    gone. The lock is let go first: a process a test left behind would go on holding it."""
    try:
        _let_go(held)
        try:
            _say(stderr, (f"\nbeeverforge: this test run was ended at its cap of {seconds:g} "
                          f"seconds. Run fewer tests at a time: name the test files your "
                          f"change touches.\n").encode())
        except OSError:
            pass  # nobody reads the terminal any more: the run is ended all the same
        for pid in _descendants():
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass  # ended already
    finally:
        os._exit(ENDED)


def _the_cap(held):
    """The timer that ends this run, or None where no cap was given."""
    seconds = float(os.environ.get(CAP) or 0)
    if not seconds:
        return None
    # the terminal as it is now: pytest puts its own file there while a test runs
    timer = threading.Timer(seconds, _end, (held, seconds, os.dup(sys.stderr.fileno())))
    timer.daemon = True
    timer.start()
    return timer


def _the_only_run():
    """The lock this run holds until it ends, on this very file so a box that lets an agent write
    nowhere else still has it. None where the file system has no locks: no run is refused then."""
    import fcntl

    held = open(__file__)  # noqa: SIM115 — held open for as long as the run lasts
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        held.close()
        if os.environ.get("PYTEST_XDIST_WORKER"):
            raise pytest.UsageError(
                "beeverforge: this is a separate run started inside a run, without the mark of "
                "the run it is in (BEEVERFORGE_TEST_RUN), so it was refused as a run of its own. "
                "Start it with the environment of the test that starts it, as it is, and keep "
                "BEEVERFORGE_TEST_RUN in it.") from None
        raise pytest.UsageError(
            "beeverforge: another test run of this session has not ended, and the box has room for "
            "one at a time. Wait for it, or stop it, then run this one.") from None
    except OSError:
        held.close()
        return None
    _let_a_fork_go_of(held)
    return held


def _let_a_fork_go_of(held) -> None:
    """A lock belongs to the open file, so a child forked without exec holds it too, and would
    keep it after this run is killed. In the child the descriptor is pointed at /dev/null:
    closing it there never unlocks the parent's. That is done once: the child's own descriptors,
    opened on the same number after it closed what it inherited, are not touched by its forks."""
    if _forks:
        _forks[0] = held
        return
    _forks.append(held)

    def in_the_child() -> None:
        mine = _forks[0]
        try:
            if mine is not None and not mine.closed:
                null = os.open(os.devnull, os.O_RDONLY)
                try:
                    os.dup2(null, mine.fileno())
                finally:
                    os.close(null)
            _forks[0] = None  # this process has no lock of the parent's left to let go of
        except OSError:
            pass  # the child goes on with the copy it has: no worse than before

    os.register_at_fork(after_in_child=in_the_child)


def _let_go(held) -> None:
    """Unlocked by name, not by closing: a process a test forked and left behind holds a copy."""
    if held is not None:
        import fcntl

        fcntl.flock(held, fcntl.LOCK_UN)
        held.close()


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_cmdline_main(config):
    if config.option.tests_for:
        _choose_the_tests(config)  # in a worker too, which is handed the command line as it was
    if hasattr(config, "workerinput") and os.environ.get(RUNNING):
        # a worker remembers the mark it was started with: its project's conftest may delete it in
        # `pytest_configure`, and a test of the worker that starts pytest must still find it
        _holding[:] = [os.environ[RUNNING]]
        try:
            yield
        finally:
            os.environ.pop(RUNNING, None)
            _holding.clear()
        return
    if (os.environ.get(RUNNING) or hasattr(config, "workerinput")
            or any(getattr(config.option, o, None) for o in _RUNS_NOTHING)):
        yield
        return
    if not _selects(config):
        raise pytest.UsageError(
            "beeverforge: the whole suite is not run in this session: the platform runs it, as the "
            "project's gate, when you have finished. Nothing was started. For the tests of the "
            "files you changed, run\n  " + os.environ.get(SCOPED, "pytest --tests-for <file or "
            "module>") + "\nor name test files, node IDs or a `-k`.")
    held = _the_only_run()
    _bound_the_workers(config)
    _drop_the_coverage_floor(config)
    os.environ[RUNNING] = str(os.getpid())
    _holding[:] = [os.environ[RUNNING]]
    timer = _the_cap(held)
    try:
        yield
    finally:
        if timer is not None:
            timer.cancel()
        os.environ.pop(RUNNING, None)
        _holding.clear()
        _let_go(held)


@pytest.hookimpl(tryfirst=True)
def pytest_sessionstart(session):
    """A `pytest_configure` of the project may have deleted the mark, and xdist starts its workers
    here: they are told of the run by it (a test that starts pytest of its own is too)."""
    if _holding and not os.environ.get(RUNNING):
        os.environ[RUNNING] = _holding[0]


def pytest_report_header():
    return list(_said)
