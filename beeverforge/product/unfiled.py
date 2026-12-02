"""The fronts a requirement's breakdown did not file, kept where the requirement is shown (#564).

A breakdown answers with a sentence per front it could not file — the vet refused it, the clock
ran out, the tracker failed — and on the panel that sentence was a toast, gone in seconds, while
the requirement's row went on looking like everything had been filed. The fronts not filed are a
loop of the ledger (`ledger.UNFILED`): opened when a breakdown ends leaving some out, closed when
the requirement's next breakdown ends, whatever it filed. The requirements read carries them
(`catalog._product_requirements`), and the page shows them beside the retry.

WHAT THE ROW SHOWS OF THEM IS A COUNT AND A SHORT CAUSE, NEVER THE SENTENCE (#488). Pasted onto the
row, the sentences were hundreds of words nobody could act on; reduced to a count alone, the reason
was gone with the toast for a breakdown asked from the panel, which has no conversation behind it.
So each front left out also keeps its whole title and its short cause, the ones the breakdown's
summary says (`WriteResult.front` and `.because`, #487), and `left_out` reads them back.

NOBODY IS CHASED ABOUT THEM: the loop's owner is this module, not the product role, so no agenda,
sweep or reminder that reads the role's loops ever sees it.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

log = logging.getLogger(__name__)

#: The owner of these loops — nobody's agenda.
OWNER = "breakdown"
#: The outcome a loop closes with when the requirement's next breakdown ends.
BROKEN_DOWN_AGAIN = "broken_down_again"


def _left_out(results) -> list:
    """The results of a breakdown that are fronts it did not file — never a card that landed,
    one that already existed, the module's verdict that nothing is to be built (#182), or that
    the product's code has not started (#992)."""
    return [r for r in results or []
            if not getattr(r, "ok", False) and not getattr(r, "nothing_to_build", False)
            and not getattr(r, "waits_for_code", False)
            and str(getattr(r, "detail", "") or "").strip()]


def not_filed(results) -> list[str]:
    """The module's sentence for each front a breakdown did not file (`_left_out`)."""
    return [str(getattr(r, "detail", "") or "").strip() for r in _left_out(results)]


def _one_line(value) -> str:
    return " ".join(str(value or "").split())


def _entry(kept) -> dict[str, str]:
    """One front's whole title and short cause, or two empty strings for what was not kept."""
    kept = kept if isinstance(kept, dict) else {}
    return {"front": _one_line(kept.get("front")), "why": _one_line(kept.get("why"))}


def _why_not_filed(results) -> list[dict[str, str]]:
    """For each front a breakdown did not file, in `not_filed`'s order: its whole title and its
    short cause, as the breakdown's summary says them (`WriteResult.front`, `.because`, #487).
    `""` for what a result does not carry: a refusal of the whole breakdown names no front, and
    an older worker's result has neither."""
    return [_entry({"front": getattr(r, "front", ""), "why": getattr(r, "because", "")})
            for r in _left_out(results)]


def record(project, number: int, results, *, now: str | None = None) -> list[str]:
    """What the requirement's breakdown just left out, written over what the last one did: the
    open loop is closed, and a new one opened when fronts were left out again. Returns the fronts
    recorded. RAISES when the ledger cannot be written — the caller logs it; the cards stand."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import UNFILED, close_by_observation, open_loop, waiting

    name = getattr(project, "name", "") or str(project)
    subject = str(int(number))
    ts = now or datetime.now(UTC).isoformat()
    rows = loop_store.read(name)
    # THIS REQUIREMENT'S, BY THE KEY: every other requirement's fronts stay as they were
    out = close_by_observation(waiting(rows, kind=UNFILED, owner=OWNER),
                               {(UNFILED, subject, ""): BROKEN_DOWN_AGAIN})
    fronts = not_filed(results)
    if fronts:
        # EACH FRONT'S TITLE AND SHORT CAUSE, BESIDE ITS SENTENCE (#488): what the row shows
        out.append(open_loop(UNFILED, subject, owner=OWNER, ts=ts,
                             context={"fronts": json.dumps(fronts, ensure_ascii=False),
                                      "why": json.dumps(_why_not_filed(results),
                                                        ensure_ascii=False)}))
    if out:
        loop_store.write(name, out)
    return fronts


def _kept_why(text, subject) -> list:
    """What a loop kept of why its fronts were not filed — `[]` for a loop written before the
    cause was kept, and for one whose record of it cannot be read, which the log says: the count
    stands either way."""
    try:
        kept = json.loads(text or "[]")
    except (ValueError, TypeError):
        kept = None
    if not isinstance(kept, list):
        log.warning("why the fronts of requirement %r were not filed could not be read; the row "
                    "says how many, with no reason", subject)
        return []
    return kept


def _open(project) -> dict[int, tuple[list[str], list]]:
    """Requirement number → the sentences of the fronts its last breakdown did not file, and what
    the loop kept of why, for every requirement that has some. RAISES when the ledger cannot be
    read."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import UNFILED, waiting

    out: dict[int, tuple[list[str], list]] = {}
    for loop in waiting(loop_store.read(getattr(project, "name", "") or str(project)),
                        kind=UNFILED, owner=OWNER):
        context = loop.context or {}
        try:
            fronts = json.loads(context.get("fronts") or "[]")
            out[int(loop.subject)] = ([str(f) for f in fronts if str(f).strip()],
                                      _kept_why(context.get("why"), loop.subject))
        except (ValueError, TypeError):
            log.warning("an unreadable unfiled-fronts loop for requirement %r was skipped",
                        loop.subject)
    return out


def open_fronts(project) -> dict[int, list[str]]:
    """Requirement number → the fronts its last breakdown did not file, for every requirement that
    has some. RAISES when the ledger cannot be read; the caller says so."""
    return {number: fronts for number, (fronts, _why) in _open(project).items()}


def left_out(project) -> dict[int, list[dict[str, str]]]:
    """Requirement number → one `{"front", "why"}` for each front its last breakdown did not file:
    the front's whole title and its short cause, never the sentence (#488).

    ONE ENTRY PER FRONT `open_fronts` COUNTS, so the row's count and its reasons cannot disagree. A
    front whose cause was not kept — a loop written before it was, a refusal of the whole
    breakdown — is an entry of two empty strings, and the page says no short reason was recorded.
    RAISES when the ledger cannot be read; the caller says so."""
    return {number: [_entry(why[i] if i < len(why) else None) for i in range(len(fronts))]
            for number, (fronts, why) in _open(project).items()}
