"""A pytest plugin: what an agent's own test runs may take of the box (#639).

IT RUNS IN THE BOX, UNDER THE PROJECT'S OWN PYTEST. `session_tests.GuardedBox` copies this file
there and names it in `PYTEST_PLUGINS`, so every pytest an agent's shell starts loads it, whatever
the command is called (`pytest`, `python -m pytest`, `.venv/bin/pytest`). So it imports the
standard library and pytest only, and nothing newer than Python 3.8.

MEASURED (2026-11-21, a box of 2 CPUs and 3.6 GiB): an executor had three suites running at once,
20 workers between them, over a project whose own gate runs one worker. The kernel killed 4 of them
in an hour and the host stopped answering. The gate itself passed. Two limits follow:

- AT MOST THE PROJECT'S OWN NUMBER OF WORKERS, whatever `-n` asks. The number is read after the
  command line is parsed and before pytest-xdist reads it, so no flag of either raises it.
- ONE RUN AT A TIME in a session. A second one is refused, naming the first.
"""

from __future__ import annotations

import argparse
import os

import pytest

#: The most workers a run may start: a number, `auto`, or "" when the project's test command names
#: none — then what its own `addopts` name, else 1, which is what a pytest without `-n` is.
WORKERS = "BEEVERFORGE_TEST_WORKERS"
#: Set by a run for what it starts: a pytest-xdist worker, or a test that runs pytest itself. Both
#: are inside a run that is already bounded, so the guard leaves them alone.
RUNNING = "BEEVERFORGE_TEST_RUN"

#: What pytest answers without running a test.
_RUNS_NOTHING = ("help", "version", "markers", "showfixtures", "show_fixtures_per_test",
                 "cacheshow", "collectonly")

_said: list[str] = []


def _most_workers(config) -> int:
    declared = os.environ.get(WORKERS, "")
    if not declared:
        parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
        parser.add_argument("-n", "--numprocesses", default="")
        declared = parser.parse_known_args([str(a) for a in config.getini("addopts")])[0
                                           ].numprocesses
    if declared in ("auto", "logical"):
        return max(1, config.hook.pytest_xdist_auto_num_workers(config=config))
    return max(1, int(declared)) if declared.isdigit() else 1


def _bound_the_workers(config) -> None:
    option = config.option
    if not hasattr(option, "numprocesses"):
        return  # no pytest-xdist here: a run is one process already
    most = _most_workers(config)
    if option.numprocesses:
        asked, option.maxprocesses = option.numprocesses, min(option.maxprocesses or most, most)
        cut = not isinstance(asked, int) or asked > most
    else:
        asked = []  # `--tx 8*popen` starts workers without a `-n`
        for spec in option.tx or []:
            times, star, rest = str(spec).partition("*")
            asked += [rest] * int(times) if star and times.isdigit() else [spec]
        option.tx, cut = asked[:most], len(asked) > most
    if cut:
        _said.append(f"beeverforge: at most {most} test worker(s) run here, as in this project's "
                     f"own test command, whatever the command line asks for")


def _the_only_run():
    """The lock this run holds until it ends, on this very file so a box that lets an agent write
    nowhere else still has it. None where the file system has no locks: no run is refused then."""
    import fcntl

    held = open(__file__)  # noqa: SIM115 — held open for as long as the run lasts
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        held.close()
        raise pytest.UsageError(
            "beeverforge: another test run of this session has not ended, and the box has room for "
            "one at a time. Wait for it, or stop it, then run this one.") from None
    except OSError:
        held.close()
        return None
    return held


def _let_go(held) -> None:
    """Unlocked by name, not by closing: a process a test forked and left behind holds a copy."""
    if held is not None:
        import fcntl

        fcntl.flock(held, fcntl.LOCK_UN)
        held.close()


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_cmdline_main(config):
    if os.environ.get(RUNNING) or any(getattr(config.option, o, None) for o in _RUNS_NOTHING):
        yield
        return
    held = _the_only_run()
    _bound_the_workers(config)
    os.environ[RUNNING] = str(os.getpid())
    try:
        yield
    finally:
        os.environ.pop(RUNNING, None)
        _let_go(held)


def pytest_report_header():
    return list(_said)
