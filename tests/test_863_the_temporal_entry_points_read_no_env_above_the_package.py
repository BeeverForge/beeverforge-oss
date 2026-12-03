"""#863: the worker, the starter and the schedule read only the working directory's `.env` and the
operator file, never a `.env` in a directory above the installed package — as the command line and
`serve` do since #738.

A bare `load_dotenv()` walks up from the CALLING MODULE'S directory to the root, so a clone inside a
larger workspace loaded another project's `.env` through any of the three Temporal entry points.

THE REPRODUCTION IS #738's. `_relocated` gives each real `main` — same body, same module globals —
a `co_filename` inside a temp tree with a `.env` two levels above the package, and the working
directory elsewhere. With the fix nothing walks up, so the relocation changes nothing.

`main`'S OWN PATH, WITHOUT AN ENGINE. Every `main` calls `former_names.warn(...)` right after its
loads, as an attribute of the module. The test makes that call raise `_Stop`, so the coroutine ends
there: no connect, no registry seed, no listener, no Temporal environment and no wait.

THE OPERATOR FILE WAS NOT READ BEFORE BY A DIRECT `main`. Run with `python -m`, the starter and the
schedule never read `~/.beeverforge/env` until #863 (only `beeverforge up` and the command line
did), so the operator-file tests are red on the base; the cwd-wins tests are green before and after.
"""

import asyncio
import os
import sys
import types

import pytest

from beeverforge import former_names
from beeverforge.runtime.temporal import schedule, starter, worker


class _Stop(Exception):
    """Raised where `main` hands over to the carry-over, right after its environment loads."""


def _relocated(func, file_path):
    """`func`'s own code and globals, under an on-disk filename at `file_path`."""
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text("")
    return types.FunctionType(func.__code__.replace(co_filename=str(file_path)), func.__globals__)


def _isolated(monkeypatch, tmp_path, cwd, *names):
    """cwd is `cwd`, HOME is an empty dir of its own, and none of `names` is set beforehand."""
    cwd.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(cwd)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for name in (*names, "PYTHON_DOTENV_DISABLED"):
        monkeypatch.delenv(name, raising=False)
    return home


def _a_env_above_a_package(tmp_path, module):
    """#738's layout: `tmp/a/.env` holds another project's token, two levels above a clone at
    `tmp/a/b/beeverforge-oss`."""
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / ".env").write_text("JIRA_API_TOKEN=not-mine\n")
    return tmp_path / "a" / "b" / "beeverforge-oss" / "beeverforge" / module


ENTRIES = {
    "worker": (worker, "runtime/temporal/worker.py", ["worker"]),
    "starter": (starter, "runtime/temporal/starter.py", ["starter", "proj", "1"]),
    "schedule": (schedule, "runtime/temporal/schedule.py", ["schedule"]),
}


def _run_until_the_carry_over(monkeypatch, entry, file_path):
    """Run `entry`'s relocated `main` up to the carry-over that follows its loads."""
    module, _, argv = ENTRIES[entry]

    def _stop(*_a, **_k):
        raise _Stop

    monkeypatch.setattr(former_names, "warn", _stop)
    monkeypatch.setattr(sys, "argv", argv)
    main = _relocated(module.main, file_path)
    with pytest.raises(_Stop):
        asyncio.run(main())


def _reads_no_env_above_the_package(monkeypatch, tmp_path, entry):
    _isolated(monkeypatch, tmp_path, tmp_path / "elsewhere", "JIRA_API_TOKEN")
    _run_until_the_carry_over(monkeypatch, entry, _a_env_above_a_package(tmp_path, ENTRIES[entry][1]))
    assert "JIRA_API_TOKEN" not in os.environ, os.environ.get("JIRA_API_TOKEN")


def test_the_worker_reads_no_env_above_the_package(monkeypatch, tmp_path):
    _reads_no_env_above_the_package(monkeypatch, tmp_path, "worker")


def test_the_starter_reads_no_env_above_the_package(monkeypatch, tmp_path):
    _reads_no_env_above_the_package(monkeypatch, tmp_path, "starter")


def test_the_schedule_reads_no_env_above_the_package(monkeypatch, tmp_path):
    _reads_no_env_above_the_package(monkeypatch, tmp_path, "schedule")


def _reads_the_working_directorys_env_and_it_wins(monkeypatch, tmp_path, entry):
    proj = tmp_path / "proj"
    home = _isolated(monkeypatch, tmp_path, proj, "BEEVERFORGE_863_FROM_CWD", "BEEVERFORGE_863_BOTH")
    (proj / ".env").write_text("BEEVERFORGE_863_FROM_CWD=cwd\nBEEVERFORGE_863_BOTH=cwd\n")
    (home / ".beeverforge").mkdir()
    (home / ".beeverforge" / "env").write_text("BEEVERFORGE_863_BOTH=operator\n")
    # Run from the checkout root, the real layout: the package sits under the working directory.
    _run_until_the_carry_over(monkeypatch, entry, proj / "beeverforge" / ENTRIES[entry][1])
    assert os.environ.get("BEEVERFORGE_863_FROM_CWD") == "cwd"
    assert os.environ.get("BEEVERFORGE_863_BOTH") == "cwd"


def test_the_worker_reads_the_working_directorys_env_and_it_wins(monkeypatch, tmp_path):
    _reads_the_working_directorys_env_and_it_wins(monkeypatch, tmp_path, "worker")


def test_the_starter_reads_the_working_directorys_env_and_it_wins(monkeypatch, tmp_path):
    _reads_the_working_directorys_env_and_it_wins(monkeypatch, tmp_path, "starter")


def test_the_schedule_reads_the_working_directorys_env_and_it_wins(monkeypatch, tmp_path):
    _reads_the_working_directorys_env_and_it_wins(monkeypatch, tmp_path, "schedule")


def _reads_the_operator_file(monkeypatch, tmp_path, entry):
    proj = tmp_path / "proj"
    home = _isolated(monkeypatch, tmp_path, proj, "BEEVERFORGE_863_FROM_OPERATOR")
    (home / ".beeverforge").mkdir()
    (home / ".beeverforge" / "env").write_text("BEEVERFORGE_863_FROM_OPERATOR=operator\n")
    _run_until_the_carry_over(monkeypatch, entry, proj / "beeverforge" / ENTRIES[entry][1])
    assert os.environ.get("BEEVERFORGE_863_FROM_OPERATOR") == "operator"


def test_the_worker_reads_the_operator_file(monkeypatch, tmp_path):
    _reads_the_operator_file(monkeypatch, tmp_path, "worker")


def test_the_starter_reads_the_operator_file(monkeypatch, tmp_path):
    _reads_the_operator_file(monkeypatch, tmp_path, "starter")


def test_the_schedule_reads_the_operator_file(monkeypatch, tmp_path):
    _reads_the_operator_file(monkeypatch, tmp_path, "schedule")
