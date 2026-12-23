"""Run one command in a checkout of another commit, beside the card's own tree and never in it."""

from __future__ import annotations

import logging
import shlex
from typing import Protocol

from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.orchestrator.base_red import _checkout_dir

log = logging.getLogger("beeverforge.at_a_commit")


class _Box(Protocol):
    def run(self, *, workspace: Workspace, command: str, timeout: int) -> tuple[int, str]: ...


def run_at(box: _Box, ws: Workspace, ref: str, command: str, *, timeout: int,
           scope: str = "") -> tuple[int, str] | None:
    """`(exit code, output)` of `command` at the root of a checkout of `ref`, or None when `ref`
    could not be checked out or the box could not run it. The checkout is a sibling worktree under
    a name of this job's own, removed on every way out; the card's tree is not read or written."""
    where = shlex.quote(_checkout_dir(ws.branch, ref, f"{scope}\0at"))
    drop = f"git worktree remove --force {where} >/dev/null 2>&1; rm -rf {where}"
    try:
        box.run(workspace=ws, command=drop, timeout=60)  # a leftover of an earlier try
        rc, out = box.run(workspace=ws, timeout=120,
                          command=f"git worktree add --detach {where} {shlex.quote(ref)}")
        if rc != 0:
            log.warning("could not check %s out to run a gate at it: %s", ref, out[-200:])
            return None
        return box.run(workspace=ws, command=f"cd {where} && {command}", timeout=timeout)
    except Exception as exc:  # "could not run", which no caller reads as an answer
        log.warning("a gate could not be run at %s (%s)", ref, str(exc)[:160])
        return None
    finally:
        try:
            box.run(workspace=ws, command=drop, timeout=60)
        except Exception as exc:  # logged: the sibling is the only thing left
            log.warning("could not remove the checkout %s (%s)", where, str(exc)[:160])
