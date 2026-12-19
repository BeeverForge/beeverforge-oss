"""What an agent's coding pass is told, and held to, about the project's own tests (#639).

Two halves over one reading of the manifest's `validate:`:

- `how_to_test` is what the brief says: the project's own test command, as it is written, focused
  tests otherwise, and one test command at a time. Any language: the commands are the project's.
- `GuardedBox` is the box as the pass is handed it: each command the pass runs carries the pytest
  plugin of `session_guard.py`, which bounds the runs the agent starts. Only for a project whose
  gates run pytest. The gates themselves run in the box as it is, and are not bounded by this.

WHAT GETS AROUND THE GUARD, said plainly: no pytest or pytest-xdist flag that sets a number of
workers, and no `PYTEST_ADDOPTS`. An agent that unloads the plugin by its name, or runs pytest in
an environment it emptied (`env -i`, `tox`), does; the brief tells it not to. A command that
REPLACES `PYTHONPATH` fails by the plugin's name rather than running unbounded.
"""

from __future__ import annotations

import argparse
import functools
import logging
import re
import shlex
from pathlib import Path

from beeverforge.adapters.agent.base import HowToTest
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.contracts import Manifest
from beeverforge.contracts.criteria import test_gates
from beeverforge.orchestrator.base_red import runner_of
from beeverforge.orchestrator.validation import applicable_validations, gate_commands

log = logging.getLogger("beeverforge.session_tests")

#: The name the guard is imported by in the box, and the variable that carries its bound there
#: (`session_guard.WORKERS`: that module imports pytest, which this platform does not install).
GUARD = "beeverforge_session_guard"
WORKERS = "BEEVERFORGE_TEST_WORKERS"
_GUARD_SOURCE = Path(__file__).with_name("session_guard.py")
_END = "BEEVERFORGE_END_OF_FILE"
_SHELL_WORDS = frozenset("();<>|&")


def _test_commands(manifest: Manifest) -> dict[str, str]:
    """`{command: gate}` for every gate of the project that runs tests: the repository's own, and
    each component's, because which components a change touches is not known before it is made."""
    found: dict[str, str] = {}
    for touched in ([], *([name] for name in manifest.components)):
        for name, command in gate_commands(applicable_validations(touched, manifest)).items():
            if test_gates([f"{name}: {command}"]):
                found.setdefault(command, name)
    return found


def pytest_arguments(command: str) -> list[list[str]]:
    """The arguments of each pytest a shell command runs, up to where the shell ends that command;
    [] for a command that runs none, or that this cannot read."""
    lexer = shlex.shlex(command.replace("\\\n", " ").replace("\n", " ; "), posix=True,
                        punctuation_chars=True)
    lexer.whitespace_split, lexer.commenters = True, ""
    try:
        words = list(lexer)
    except ValueError:
        return []
    runs: list[list[str]] = []
    inside = False
    for word in words:
        if word and set(word) <= _SHELL_WORDS:
            inside = False
        elif inside:
            runs[-1].append(word)
        elif word.rsplit("/", 1)[-1] == "pytest":
            inside = True
            runs.append([])
    return runs


def workers_declared(commands) -> str:
    """The smallest number of workers the project's own test commands give pytest-xdist (`-n 1`),
    `auto` when that is all they say, "" when none names any. The smallest, because it is the one
    number every gate of the project is known to fit the box with."""
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("-n", "--numprocesses", nargs="?", default="")
    named = {parser.parse_known_args(run)[0].numprocesses or ""
             for command in commands for run in pytest_arguments(command)}
    numbers = sorted(int(n) for n in named if n.isdigit() and int(n) > 0)
    return str(numbers[0]) if numbers else "auto" if named & {"auto", "logical"} else ""


def _guarded(commands) -> bool:
    """Whether the guard fits this project: a gate runs pytest, and none sets `PYTHONPATH` itself.
    An agent would write that command as the project does, and lose the plugin's folder with it."""
    return (any(runner_of(c) for c in commands)
            and not any(re.search(r"(?<!\w)PYTHONPATH=", c) for c in commands))


def how_to_test(manifest: Manifest) -> HowToTest | None:
    """What the brief tells a coding pass about running this project's tests, or None for a
    project with no gate that runs any."""
    commands = _test_commands(manifest)
    if not commands:
        return None
    return HowToTest(commands=[f"{name}: {command}" for command, name in commands.items()],
                     workers=(workers_declared(commands) or "1") if _guarded(commands) else "")


def for_the_agent(box, manifest: Manifest):
    """`box` as a coding pass is handed it: guarded where the project's gates run pytest, and the
    box itself where they do not."""
    commands = _test_commands(manifest)
    return GuardedBox(box, workers_declared(commands)) if _guarded(commands) else box


class GuardedBox:
    """A box whose every command carries the guard. Everything but `run` is the box's own, read
    and set through this one, so a harness finds each optional capability where it was."""

    def __init__(self, box, workers: str) -> None:
        vars(self).update(_box=box, _workers=workers, _armed=None)

    def __getattr__(self, name: str):
        return getattr(self._box, name)

    def __setattr__(self, name: str, value) -> None:
        setattr(self._box, name, value)

    @property
    def run(self):
        """The box's `run`, with its own signature (a harness asks it for `on_output`)."""
        there = self._box.run

        @functools.wraps(there)
        def run(*, workspace: Workspace, command: str, **how):
            return there(workspace=workspace, command=self._arm(workspace) + command, **how)
        return run

    def _arm(self, workspace: Workspace) -> str:
        """The exports every command of this pass starts with, the guard staged on the first one.

        IN THE CHECKOUT'S OWN GIT DIRECTORY: it is private to the job, never committed, readable
        under every harness's sandbox, and goes with the checkout. A box where it cannot be put
        runs the pass as it always did, and the log says so: the bound is worth less than the
        pass."""
        if self._armed is None:
            rc, out = self._box.run(workspace=workspace, timeout=60, command=(
                'd="$(git rev-parse --absolute-git-dir)/beeverforge-session" && mkdir -p "$d" && '
                f"cat > \"$d/{GUARD}.py\" <<'{_END}' || exit 1\n"
                f"{_GUARD_SOURCE.read_text(encoding='utf-8')}\n{_END}\n"
                'printf "%s\\n" "$d"'))
            where = out.strip().rpartition("\n")[2].strip()
            armed = ""
            if rc == 0 and where.startswith("/"):
                armed = (f'export PYTHONPATH={shlex.quote(where)}"${{PYTHONPATH:+:$PYTHONPATH}}" '
                         f'PYTEST_PLUGINS={GUARD}"${{PYTEST_PLUGINS:+,$PYTEST_PLUGINS}}" '
                         f"{WORKERS}={shlex.quote(self._workers)}; ")
            else:
                log.warning("BEEVERFORGE_SESSION_UNGUARDED the test runs this pass starts are not "
                            "bounded: the guard could not be put in the box (exit %s: %s)", rc,
                            out.strip()[-200:])
            vars(self)["_armed"] = armed
        return self._armed
