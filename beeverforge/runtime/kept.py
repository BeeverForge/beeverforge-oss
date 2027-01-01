"""What a job that ended with no answer had done, kept until the job its answer starts (ADR-0065).

A job parked on a person held its documents, its question and its place in the work in the engine
alone, so the day it ended all of it was gone and the card began again. Its code was on the card's
branch; nothing said so to the next job.

ONE SMALL FILE PER CARD in the deployment's state directory, readable by its owner only (it holds
the text of a document), replaced when the card's job ends again and taken away when a new job
starts with it. What a person can open is the branch and, for documents, a branch of the product's
context repository (`unanswered.py`); this is the factory's own copy.

NEVER RAISES: work that could not be kept is said by the caller, in the sentence the card is told.
"""

from __future__ import annotations

import logging
from pathlib import Path
from urllib.parse import quote, unquote

from beeverforge.contracts.run import KeptWork

log = logging.getLogger("beeverforge.kept")


def _folder(project: str) -> Path:
    from beeverforge.namespace import _state_dir

    return _state_dir() / "kept" / quote(project, safe="")


def _path(project: str, card: str) -> Path:
    from beeverforge.contracts.refs import canonical_ref

    return _folder(project) / f"{quote(canonical_ref(card), safe='')}.json"


def keep(project: str, card: str, work: KeptWork) -> bool:
    """Keep `work` for `card`'s next job. Whether it was written."""
    from beeverforge.util.filelock import replace_atomically

    try:
        replace_atomically(_path(project, card), work.model_dump_json())
        return True
    except OSError as exc:
        log.error("BEEVERFORGE_WORK_NOT_KEPT %s %s — what its job had done could not be written "
                  "down (%s)", project, card, exc)
        return False


def of(project: str, card: str) -> KeptWork | None:
    """What was kept for `card`, or None: nothing was, or it cannot be read, which is said."""
    path = _path(project, card)
    try:
        return KeptWork.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        log.warning("BEEVERFORGE_KEPT_WORK_UNREAD %s %s (%s): its next job starts from the card's "
                    "branch alone", project, card, str(exc)[:160])
        return None


def cards(project: str) -> set[str]:
    """The cards of `project` whose job ended with no answer and whose work is kept."""
    try:
        return {unquote(p.stem) for p in _folder(project).glob("*.json")}
    except OSError as exc:
        log.warning("BEEVERFORGE_KEPT_WORK_UNREAD %s (%s)", project, exc)
        return set()


def answered(project: str, card: str, choice: str) -> str | None:
    """Write the option a person chose for the question the job ended on. None when nothing was
    kept or it asked nothing; "" when `choice` is not one of its options; else the words the next
    job is told."""
    work = of(project, card)
    if work is None or work.decision is None:
        return None
    option = work.decision.option(choice)
    if option is None:
        return ""
    said = option.as_told()
    return said if keep(project, card, work.model_copy(update={"answer": said})) else ""


def for_the_next_job(project: str, card: str) -> dict:
    """What a new job of `card` is started with beside its usual parameters (`JobParams`): `{}`, or
    the work it takes up and the change it belongs to."""
    work = of(project, card)
    if work is None:
        return {}
    return {"takes_up": work, "change": work.change, "another_pass": work.another_pass,
            "passes_spent": work.passes_spent,
            **({"passes_asked": work.passes_asked} if work.passes_asked is not None else {}),
            **({"passes_granted": work.passes_granted} if work.passes_granted else {})}


def taken_up(project: str, card: str) -> None:
    """A job started with it: the file goes, so no later job starts from an older one's work."""
    try:
        _path(project, card).unlink(missing_ok=True)
    except OSError as exc:
        log.warning("BEEVERFORGE_KEPT_WORK_STAYS %s %s (%s): it was taken up and its file could "
                    "not be removed", project, card, exc)
