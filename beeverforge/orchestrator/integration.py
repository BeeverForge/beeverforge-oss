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
from dataclasses import dataclass
from typing import TYPE_CHECKING

from beeverforge.contracts.refs import canonical_ref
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


@dataclass(frozen=True)
class Merged:
    """One commit of the base in the files in conflict: its card is "" when it names none."""

    sha: str
    subject: str
    card: str


def what_was_merged(job: JobRunner, ws: Workspace, tip: str,
                    started: merge_conflict.Started) -> list[Merged]:
    """The base's commits in the files in conflict since the branch left it, newest first; [] when
    none could be read."""
    if not started.files:
        return []
    rc, out = merge_conflict.in_the_box(
        job.sandbox, ws, f"git --literal-pathspecs log --no-merges -n {_COMMITS} "
        f"--format='%x1e%h%x1f%s%x1f%b' {shlex.quote(tip)}..{shlex.quote(started.base_sha)} "
        f"-- {_files(started)}", "read what the base changed in the files in conflict")
    found = []
    for entry in out.split("\x1e") if rc == 0 else ():
        if entry.count("\x1f") < 2:
            continue
        # the line ends only: a bare `strip()` takes the separator of an empty body with them
        sha, subject, body = entry.strip("\n").split("\x1f", 2)
        named = _SUBJECT.search(subject) or _TRAILER.search(body)
        found.append(Merged(sha, subject, named.group(1) if named else ""))
    return found


def cards(theirs: list[Merged], *, but: str) -> list[str]:
    """The cards those commits came from, each once, leaving out `but`, the card in conflict."""
    mine = canonical_ref(but)
    return list(dict.fromkeys(m.card for m in theirs if m.card and canonical_ref(m.card) != mine))


def _files(started: merge_conflict.Started) -> str:
    return " ".join(shlex.quote(f) for f in started.files)


def the_other_side(job: JobRunner, ws: Workspace, theirs: list[Merged],
                   started: merge_conflict.Started, base: str) -> str:
    """What was merged to the base in the files in conflict, and the conflicts, as text for the
    pass; "" when neither could be read."""
    said = []
    if theirs:
        said.append(f"What was merged to `{base}` in these files:\n" + _commits(job, theirs))
    rc, out = merge_conflict.in_the_box(
        job.sandbox, ws, f"git --literal-pathspecs diff -- {_files(started)}",
        "read the conflicts")
    if rc == 0 and out.strip():
        more = ("\n[cut here; the files hold the rest]" if len(out) > _CONFLICT_CHARS else "")
        said.append("The conflicts, as git marks them:\n" + out[:_CONFLICT_CHARS].rstrip() + more)
    return "\n\n".join(said)


def _commits(job: JobRunner, theirs: list[Merged]) -> str:
    lines, asked = [], set()
    for m in theirs:
        lines.append(f"- {m.sha} {m.subject}")
        if m.card and m.card not in asked and len(asked) < _CARDS:
            asked.add(m.card)
            if objective := _objective(job, m.card):
                lines.append(f"  its card's objective: {objective}")
    return "\n".join(lines)


def _objective(job: JobRunner, card: str) -> str:
    try:
        return " ".join((job.tracker.get_ticket(card).objective or "").split())[:_OBJECTIVE_CHARS]
    except Exception as exc:  # noqa: BLE001 — a card that cannot be read is named by its commit
        log.warning("BEEVERFORGE_CONFLICT_CARD_UNREAD card %s, merged to the base, could not be "
                    "read for the pass on its conflict (%s)", card, str(exc)[:160])
        return ""
