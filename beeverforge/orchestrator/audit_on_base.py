"""Whether a red dependency audit is the card's, or the base's too.

AN ADVISORY IS PUBLISHED ON A DAY, NOT BY A CHANGE. An audit that passed yesterday goes red today on
a package the card never touched, and a repair then bumps it inside an unrelated card, or finds
nothing to change. So a red audit is asked one question before anything is spent on it: are the same
advisories red on the base? The ones that are belong to the base, and go on the project's one hold
(`base_red_hold`); the ones that are not are the card's.

MEASURED, AND NOT READ FROM THE PROOF. What `box prove` stored about the base is a list of one day,
and this is the one kind of gate whose answer moves while the commit stands still.

ONLY AN AUDIT THAT READS A FILE OF THE REPOSITORY CAN BE ASKED OF THE BASE (`npm audit` reads its
lock file, `pip-audit -r` the requirements): it is run again on a checkout of the base. One that
reads what is INSTALLED (`pip-audit` alone, `dotnet list package`) cannot: a checkout has not the
base's packages, and no look at the files the card changed says what its `setup:` would have
installed without them, since a setup may read any of them. That is "cannot say", and None is never
"the base's": the card is then repaired as it always was.
"""

from __future__ import annotations

import logging
import re
from typing import Protocol

from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.policy.scanners import same_as

log = logging.getLogger("beeverforge.audit_on_base")

_ADVISORY = re.compile(
    r"\b(GHSA(?:-[0-9a-z]{4}){3}|(?:CVE|PYSEC|RUSTSEC|GO|MAL)-\d{4}-\d+)\b", re.IGNORECASE)
#: An audit of what is written in the repository, whatever is installed.
_READS_A_FILE = re.compile(r"^(?:npm|pnpm|yarn) audit$|^(?:osv-scanner|cargo-?|composer|bundle)")
_NAMES_A_FILE = re.compile(r"\s(?:-r|--requirement)[\s=]")


class _Box(Protocol):
    def run(self, *, workspace: Workspace, command: str, timeout: int) -> tuple[int, str]: ...


def advisories(output: str) -> frozenset[str]:
    """Every advisory an audit's output names, as its publisher writes it: a GitHub one is lower
    case after its prefix, every other is upper case. One spelling, because the journal, the hold
    and the card are searched for it."""
    return frozenset("GHSA" + found[4:].lower() if found[:4].upper() == "GHSA" else found.upper()
                     for found in _ADVISORY.findall(output or ""))


def _on_the_base(box: _Box, ws: Workspace, ref: str, command: str, timeout: int,
                 scope: str) -> frozenset[str] | None:
    """The advisories red on `ref`, or None when that could not be said: an audit of what is
    installed, or one that could not read what it audits."""
    from beeverforge.orchestrator.at_a_commit import run_at

    if not (_READS_A_FILE.match(same_as(command)[0]) or _NAMES_A_FILE.search(f" {command} ")):
        return None
    ran = run_at(box, ws, ref, command, timeout=timeout, scope=scope)
    if ran is None:
        return None
    rc, out = ran
    # red with nothing named is an audit that could not read what it audits, not a green one
    return frozenset() if rc == 0 else advisories(out) or None


def compare(box: _Box, ws: Workspace, ref: str, command: str, *, criteria: str, timeout: int,
            scope: str = "") -> tuple[frozenset[str], frozenset[str]] | None:
    """`(the advisories red on the base too, the ones the card answers for)`, or None when it
    cannot be said.

    THE AUDIT IS RUN AGAIN ON THE CARD, because a gate keeps only the end of what it printed, and an
    advisory cut off the top would be excused unread. A CARD THAT IS ABOUT AN ADVISORY OWES IT: one
    its criteria name, or every one when they name the audit itself."""
    try:
        rc, out = box.run(workspace=ws, command=command, timeout=timeout)
        ours = advisories(out)
        if rc == 0 or not ours:
            return None
        base = _on_the_base(box, ws, ref, command, timeout, scope)
    except Exception as exc:  # a timeout or a dead box is "cannot say", never "the base's"
        log.warning("the audit could not be compared with the base (%s)", str(exc)[:160])
        return None
    if base is None:
        return None
    if re.search(rf"\b{re.escape(same_as(command)[0])}\b", criteria, re.IGNORECASE):
        return frozenset(), ours
    theirs = (ours & base) - advisories(criteria)
    return theirs, ours - theirs
