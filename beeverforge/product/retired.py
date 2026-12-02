"""Which requirement numbers have been used anywhere, so none is ever minted twice (#490).

A requirement's number is its identity and vocabulary shared with the client (ADR-0026). The corpus
holds only the files the context repository has NOW, so a requirement removed from it — to start
over, as a product once did — took its number with it: the next requirement was minted with it, and
the delivery loop of a card already merged under the old one went on asking whether "requirement 1"
worked, about a new requirement 1 that had nothing to do with that card.

A NUMBER IS RETIRED by whatever still remembers it, three sources read here:

    the cards     a card's `## Source` cites it (the module reads the board)
    the ledger    a loop's subject or a release's `requirement` holds it
    the history   a `NNNN-slug.md` was ever added under the requirements directory

Kept out of `corpus.py`, which parses files and runs no git, and out of `module.py`, which gathers
the three (`ProductModule.next_requirement_number`).

UNREADABLE IS NEVER EMPTY. `numbers_in_history` answers `None` when it could not read the history
and says so in the log; only `retired` treats that as nothing, once, where the sources are joined.
"""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Iterable
from pathlib import PurePosixPath

from beeverforge.memory.ledger import ACCEPTANCE
from beeverforge.product.corpus import TEMPLATE_NUMBER, number_in_file_name

log = logging.getLogger("beeverforge.product")


def numbers_in_history(docs_path: str, requirements_dir: str) -> set[int] | None:
    """Every requirement number ever ADDED under `requirements_dir` in the context repository at
    `docs_path` — removed since or not — or `None` when the history could not be read.

    One `git log` of the files added (`--diff-filter=A`), their names only. The template's number
    is not a requirement's. Never raises: a checkout without `.git`, a shallow one that fails, or
    no checkout at all is `None` and a warning."""
    if not str(docs_path or "").strip():
        log.warning("the context repository's history was not read: the product has no checkout, "
                    "so only the cards and the ledger retire requirement numbers")
        return None
    argv = ["git", "-C", str(docs_path), "log", "--format=", "--name-only", "--no-renames",
            "--diff-filter=A", "HEAD", "--", str(requirements_dir or "requirements")]
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("could not read the history of %s (%s); only the cards and the ledger retire "
                    "requirement numbers", docs_path, exc)
        return None
    if done.returncode != 0:
        log.warning("could not read the history of %s (%s); only the cards and the ledger retire "
                    "requirement numbers", docs_path, (done.stderr or "").strip()[:200])
        return None
    return _added(done.stdout)


def _added(listing: str) -> set[int]:
    """The requirement numbers in a `git log --name-only` listing, blank separators skipped."""
    out: set[int] = set()
    for line in (listing or "").splitlines():
        number = number_in_file_name(PurePosixPath(line.strip()).name) if line.strip() else None
        if number is not None and number != TEMPLATE_NUMBER:
            out.add(number)
    return out


def numbers_in_ledger(rows: Iterable) -> set[int]:
    """The requirement numbers the ledger's loops hold, open or closed: the subject of a
    requirement's own loop (`followup.a_requirements_loop` — the product's delivery or acceptance,
    never a defect's or a card's), and the `requirement` a release's acceptance records.

    ONLY THOSE. A question, a card's question, a remedy or a finding has a card's or an issue's
    number for its subject: counted here, a question about card 812 would mint REQ-0813 next."""
    from beeverforge.product.followup import OWNER, a_requirements_loop

    out: set[int] = set()
    for loop in rows or ():
        if a_requirements_loop(loop):
            out.add(int(loop.subject))
        marks = getattr(loop, "context", None) or {}
        released = str(marks.get("requirement") or "")
        if loop.kind == ACCEPTANCE and loop.owner == OWNER and released.isdigit():
            out.add(int(released))
    return out


def retired(cards_cited: Iterable[int], ledger: Iterable[int],
            history: Iterable[int] | None) -> set[int]:
    """Every number the three sources remember. A history that could not be read (`None`) adds
    nothing here; it was logged where it was read."""
    return {*cards_cited, *ledger, *(history or ())}
