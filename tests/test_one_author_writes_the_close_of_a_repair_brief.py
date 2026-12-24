# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

import shlex
import sys
from pathlib import Path

from beeverforge.adapters.agent.registry import HARNESSES
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox


class _Box(WorktreeSandbox):
    """A real worktree box, except that a harness CLI is written down instead of started.

    Everything else — git, the gates, the push — runs for real, so the prompt read below is the
    one the orchestrator's own caller produced, through the row's own `repair`."""

    def __init__(self, root: Path, *, heals) -> None:
        super().__init__(root=root)
        self.harness_commands: list[str] = []
        self._heals = heals

    def stage_input(self, *, workspace, text: str):
        """The real staging, plus a note of what was staged — because the FILE does not outlive
        the job (#349): `WorktreeSandbox.cleanup` removes every prompt this box wrote, so a test
        that reads one back afterwards is reading something the box was right to delete. The text
        is what these tests are about; the file was only ever the channel."""
        path = super().stage_input(workspace=workspace, text=text)
        if path:
            _STAGED[path] = text
        return path

    def harness_path(self, name: str) -> str:
        return f"/the-box/{name}"

    def run(self, *, workspace, command: str, timeout: int, on_output=None):
        if "/the-box/" in command:
            self.harness_commands.append(command)
            self._heals(Path(workspace.path))  # what the agent "did", so the run can carry on
            return 0, ""
        return super().run(workspace=workspace, command=command, timeout=timeout,
                           on_output=on_output)


#: In-box path → the text the box was handed, filled by `_Box.stage_input`. Module-level because
#: the helper below is handed a COMMAND and nothing else, and because a prompt read after the job
#: has finished cannot come from the file: `cleanup` removes it, deliberately (#349).
_STAGED: dict[str, str] = {}


#: What the shell runs before a harness, per row that has it (GHSA-6g62): a guard that reads the
#: account's files and starts nothing, and, for OpenCode, a configuration directory made for the run.
#: Read off each row's own module, as the shape tests read it, so a row that gains one is read past.
_BEFORE_THE_HARNESS = tuple(
    before for build in HARNESSES.values()
    if (before := getattr(sys.modules[type(build()).__module__], "BEFORE_THE_HARNESS", "")))


def _past_what_runs_before_the_harness(command: str) -> str:
    return next((command[len(b):].lstrip() for b in _BEFORE_THE_HARNESS if command.startswith(b)),
                command)


def _staged_prompt(command: str) -> str:
    """The prompt a harness CLI was handed. It travels OFF the command line now (#5): the box stages
    it into a file and the command is `cat <path> | harness …`.

    READ FROM WHAT THE BOX WAS HANDED, falling back to the file. The file is the channel and not
    the evidence: a box removes what it staged when the job ends, so a fixture that caches a
    command and reads its prompt in a later test — which is exactly what
    `test_one_author_writes_the_order_of_a_recovery_and_a_resume` does, once per process — would
    read a path that is correctly gone. A box with no channel keeps the prompt on argv, and that
    shape is read too."""
    parts = shlex.split(_past_what_runs_before_the_harness(command))
    if parts and parts[0] == "cat":
        path = parts[1]
        if path in _STAGED:
            return _STAGED[path]
        return Path(path).read_text(encoding="utf-8")
    return next((arg for arg in parts if "# Ticket" in arg), max(parts, key=len))
