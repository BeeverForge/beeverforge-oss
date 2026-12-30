"""The commit a job's branch is based on, told to the checks it runs (`BEEVERFORGE_BASE_COMMIT`).

A PROJECT'S TEST COMMAND MAY PICK ITS TESTS FROM THE CHANGE, and has to know what the change is
measured from. It cannot read that off the workspace's refs: the base comes in as a commit and no
ref is written (`WorktreeSandbox._read_the_forges_base`), because two jobs on one repository would
contend for `origin/<base>` and the person's clone would move. So after a rebase
`git merge-base HEAD origin/<base>` answers the OLD base. Measured: a test check that took 9 minutes
met the base's one new commit after a rebase, picked every suite and reached its 90-minute limit.

THE COMMIT IS ONE THE HOST READ (`Workspace.bases`), and it is told only when the branch holds it:
asked in the box as each command starts, newest first, so a merge that was put back leads to the
base before it. A base nobody knows is not told, and never guessed: a wrong one would leave
tests of the card's own change out of the run.

WHO IS TOLD: the project's checks, a secret scan before a push, and the builder's passes, so that
the command the builder runs picks the tests its check will. WHO IS NOT: whatever runs where there
is no change to measure (the proof of the box, a check run on the base to compare), since a
selection by an empty change runs nothing and would say the base is green; and `setup:` and the test
inventory, which are no check: an inventory has to list every test.

THROUGH THE BOX'S `prologue`, which every box puts before each command: no port grows, no command
is added to a job's walk, and what a check is recorded and compared by stays the project's own
words.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager

from beeverforge.adapters.sandbox.base import SandboxAdapter, Workspace

log = logging.getLogger("beeverforge.check_base")

VARIABLE = "BEEVERFORGE_BASE_COMMIT"

_COMMIT = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")


def rebase(sandbox: SandboxAdapter, ws: Workspace, *, base: str, remote_url: str | None) -> str:
    """`sandbox.rebase_onto_base`, after which the workspace never names a base it left behind: a
    box that rebased and did not say onto which commit leaves the base unknown."""
    before = ws.known_bases
    status = sandbox.rebase_onto_base(workspace=ws, base=base, remote_url=remote_url)
    if status == "rebased" and ws.known_bases == before:
        log.warning("the box rebased %s and did not say onto which commit of %s: the project's "
                    "checks run without %s", ws.branch, base, VARIABLE)
        ws.bases = ()
    return status


def _said_by_the_branch(commits: tuple[str, ...]) -> str:
    """The shell that sets `VARIABLE` to the first of `commits` that the branch, or the merge being
    made on it, holds, and unsets it when it holds none of them or git does not answer."""
    return (f'{VARIABLE}="$(for c in {" ".join(commits)}; do '
            'if git merge-base --is-ancestor "$c" HEAD || '
            '[ "$(git rev-parse -q --verify MERGE_HEAD)" = "$c" ]; '
            'then echo "$c"; break; fi; done 2>/dev/null)"; '
            f'if [ -n "${VARIABLE}" ]; then export {VARIABLE}; else unset {VARIABLE}; fi; ')


@contextmanager
def told(sandbox: SandboxAdapter, ws: Workspace) -> Iterator[None]:
    """The commands `sandbox` runs inside this block are told the commit the branch is based on. A
    base that is not known leaves the box exactly as it was."""
    known = tuple(c for c in reversed(getattr(ws, "known_bases", ())) if _COMMIT.fullmatch(c))
    if not known:
        yield
        return
    before = getattr(sandbox, "prologue", "")
    sandbox.prologue = before + _said_by_the_branch(known)  # type: ignore[attr-defined]
    try:
        yield
    finally:
        sandbox.prologue = before  # type: ignore[attr-defined]
