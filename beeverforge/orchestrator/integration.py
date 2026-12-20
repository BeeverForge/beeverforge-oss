"""What the pass that resolves a conflict is handed about the other side (#1303).

THE FILES' NAMES WERE ALL IT GOT, so a builder sent to keep both intents had one of them, its own
card's, and had to guess the other from the lines. What was merged to the base meanwhile has a
title, and usually a card with an objective: both are read here and handed over as data, with the
conflicts as git marks them.

EVERY READ IS BEST-EFFORT. A commit whose card cannot be read is named by its title, and a git that
does not answer leaves the pass with the names it always had: it has the files themselves.
"""

from __future__ import annotations

import logging
import re
import shlex
from typing import TYPE_CHECKING

from beeverforge.orchestrator import merge_conflict

if TYPE_CHECKING:
    from beeverforge.adapters.sandbox.base import Workspace
    from beeverforge.orchestrator.machine import JobRunner

log = logging.getLogger(__name__)

#: The base's commits named to the pass, newest first, and how many of their cards are read.
_COMMITS, _CARDS = 10, 3
#: What is quoted of one card's objective, and of the conflicts. A harness cuts what a repair is
#: handed at 12,000 characters, so the conflicts come last and leave room for what is above them.
_OBJECTIVE_CHARS, _CONFLICT_CHARS = 600, 7000

#: The card a commit came from, as the factory writes it (`JobRunner._commit`): the reference its
#: subject opens with, or the trailer it carries when the forge does not own the card.
_SUBJECT = re.compile(r"^\s*(#\d+|[A-Z][A-Z0-9]+-\d+)\b")
_TRAILER = re.compile(r"^Card: (\S+)\s*$", re.MULTILINE)


def the_other_side(job: JobRunner, ws: Workspace, tip: str, started: merge_conflict.Started,
                   base: str) -> str:
    """What was merged to the base in the files in conflict, and the conflicts, as text for the
    pass; "" when neither could be read."""
    files = " ".join(shlex.quote(f) for f in started.files)
    said = []
    rc, out = merge_conflict.in_the_box(
        job.sandbox, ws, f"git --literal-pathspecs log --no-merges -n {_COMMITS} "
        f"--format='%x1e%h%x1f%s%x1f%b' {shlex.quote(tip)}..{shlex.quote(started.base_sha)} "
        f"-- {files}", "read what the base changed in the files in conflict")
    if rc == 0 and out.strip():
        said.append(f"What was merged to `{base}` in these files:\n" + _commits(job, out))
    rc, out = merge_conflict.in_the_box(
        job.sandbox, ws, f"git --literal-pathspecs diff -- {files}", "read the conflicts")
    if rc == 0 and out.strip():
        more = ("\n[cut here; the files hold the rest]" if len(out) > _CONFLICT_CHARS else "")
        said.append("The conflicts, as git marks them:\n" + out[:_CONFLICT_CHARS].rstrip() + more)
    return "\n\n".join(said)


def _commits(job: JobRunner, out: str) -> str:
    lines, objectives = [], {}
    for entry in out.split("\x1e"):
        if entry.count("\x1f") < 2:
            continue
        # the line ends only: a bare `strip()` takes the separator of an empty body with them
        sha, subject, body = entry.strip("\n").split("\x1f", 2)
        named = _SUBJECT.search(subject) or _TRAILER.search(body)
        card = named.group(1) if named else ""
        if card and card not in objectives and len(objectives) < _CARDS:
            objectives[card] = _objective(job, card)
            if objectives[card]:
                lines.append(f"- {sha} {subject}\n  its card's objective: {objectives[card]}")
                continue
        lines.append(f"- {sha} {subject}")
    return "\n".join(lines)


def _objective(job: JobRunner, card: str) -> str:
    try:
        return " ".join((job.tracker.get_ticket(card).objective or "").split())[:_OBJECTIVE_CHARS]
    except Exception as exc:  # noqa: BLE001 — a card that cannot be read is named by its commit
        log.warning("BEEVERFORGE_CONFLICT_CARD_UNREAD card %s, merged to the base, could not be "
                    "read for the pass on its conflict (%s)", card, str(exc)[:160])
        return ""
