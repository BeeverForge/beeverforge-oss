"""The card's own commits that the forge has not seen, and what may be done with them.

A SECRET SCAN READS THE COMMITS, NOT THE FILES. A repair that deletes the file adds a commit, the
commit that brought the secret stays, and the scan is red again: a repair pass was once spent
proving that. While the commits are only the box's they can be written again as one, from the tree
as the repair left it, and the secret is in none of them.

ONLY THE CARD'S OWN UNPUSHED COMMITS ARE EVER REWRITTEN. Below them is what the forge holds (a tip
this job pushed or started from, a person's commits on the branch included) or the base, and
neither is touched. A range that cannot be told apart from those, or that holds a merge, is left as
it is. A SECRET ALREADY ON THE FORGE IS A PERSON'S: it is rotated, and no commit of ours cures it.
"""

from __future__ import annotations

import logging
import re
from typing import Protocol

from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.contracts import Manifest
from beeverforge.contracts.manifest import Gate
from beeverforge.orchestrator.validation import applicable_validations, as_gate
from beeverforge.policy.scanners import SECRET_SCAN, is_only

log = logging.getLogger("beeverforge.unpushed")

_COMMIT = re.compile(r"[0-9a-f]{40,64}")


class _Box(Protocol):
    def run(self, *, workspace: Workspace, command: str, timeout: int) -> tuple[int, str]: ...


def secret_scans(manifest: Manifest, touched: list[str]) -> dict[str, Gate]:
    """The BLOCKING gates of a change that scan for secrets and do nothing else, by name. An
    advisory one reports and decides nothing, here as everywhere."""
    gates = {name: as_gate(raw) for name, raw in applicable_validations(touched, manifest).items()}
    return {name: g for name, g in gates.items()
            if not g.advisory and is_only(g.command, SECRET_SCAN)}


def floor_of(box: _Box, ws: Workspace) -> str:
    """The newest commit under the card's own unpushed ones, or "" when it cannot be told: the tip
    the forge holds (`Workspace.lease`), else the commit the job was cut from.

    A `lease` of None is a box that cannot say what is on the remote, so nothing is the card's
    alone."""
    if ws.lease is None:
        return ""
    if ws.lease:
        return ws.lease if _COMMIT.fullmatch(ws.lease) else ""
    if ws.base_commit:
        return ws.base_commit
    rc, out = box.run(workspace=ws, timeout=60,
                      command=f"git merge-base {ws.base_branch} HEAD")
    found = out.strip().splitlines()[-1].strip() if rc == 0 and out.strip() else ""
    return found if _COMMIT.fullmatch(found) else ""


def take_back(box: _Box, ws: Workspace) -> bool:
    """Take the card's own unpushed commits back, the files untouched, so the caller's next commit
    is made from the tree alone and is the only one — a file the repair told git to ignore is then
    in no commit. False, with nothing changed, when there is none to take back or the range is not
    the card's alone."""
    floor = floor_of(box, ws)
    if not floor:
        log.warning("the commits of %s are not rewritten: which of them the forge already holds "
                    "could not be told", ws.branch)
        return False
    rc, _ = box.run(workspace=ws, timeout=60, command=(
        f"git merge-base --is-ancestor {floor} HEAD && "
        f'[ "$(git rev-parse HEAD)" != {floor} ] && '
        f'[ -z "$(git rev-list --merges {floor}..HEAD)" ] && git reset -q {floor}'))
    return rc == 0
