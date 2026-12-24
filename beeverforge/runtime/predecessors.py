"""Whether a card another card waits for was DELIVERED — one answer, from facts, for every door.

A CARD WAITS FOR A DELIVERY, AND NOTHING ELSE ENDS THE WAIT. Two things ended it and neither is one:

  - a card closed without delivery, or one nobody could find, was "reported, and the card starts":
    a prerequisite somebody withdrew let the card that needed it be built without it;
  - a closed issue was read as delivered, and a forge closes the issue the moment its pull request
    merges. On a project whose deploy is watched the change was not yet where the next card needs
    it, and could still fail to get there.

So the answer is one of six, and only the first lets the card go on:

  DELIVERED   the tracker has it closed as finished, and its record names nothing still to come
  OPEN        it is open: in the queue, in the backlog, running, in review, parked
  MERGED      its change is merged and a stage or a watched deploy its project declares is not green
  WITHDRAWN   closed as not delivered (not planned, a duplicate)
  MISSING     the tracker knows no such card
  UNREAD      the tracker or the card's record could not be read: not known, and asked again

WHAT ENDS A WITHDRAWN OR A MISSING ONE IS A PERSON. The wait is on the card, and a product admin
says the card does not wait for it, or waits for another; the platform never takes it off. Until
then the card stays where it is and every other card of the queue goes on.

A CARD THAT WAS SPLIT DELIVERS NOTHING ITSELF (`triage.delivered_numbers`): it is closed as not
delivered and its work lives in its parts, so it is delivered exactly when every one of them is —
down every generation: a part split once more under a project's size rule (#1147) is delivered
when its own parts are. A PART IS A CARD WHOSE TITLE SAYS IT WAS SPLIT FROM THAT CARD
(`split_parent_of`), or one the card's record names. A native link alone is not a split: an epic a
person closed as not planned keeps its ordinary sub-issues, and a wait on it is a wait on a card
closed without delivery, whatever they become.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from beeverforge.adapters.abilities import TRACKER

log = logging.getLogger("beeverforge.runtime.predecessors")

DELIVERED, OPEN, MERGED = "delivered", "open", "merged"
WITHDRAWN, MISSING, UNREAD = "withdrawn", "missing", "unread"

#: The answers that end only by a person's word: no delivery is coming.
A_PERSON_ENDS = frozenset({WITHDRAWN, MISSING})

#: How far down a wait follows a split card: its parts, theirs when a part was split once more, and
#: one level past what pre-flight makes (#1147), so a split a person made by hand is followed and
#: a loop ends.
SPLIT_DEPTH = 4


@dataclass(frozen=True)
class Verdict:
    """One predecessor's answer. `why` is what could not be read; `part` the part of a split card
    that answered for it, as the tracker names it."""

    kind: str
    why: str = ""
    part: str = ""

    @property
    def delivered(self) -> bool:
        return self.kind == DELIVERED


def _history(project, ref: str):
    """`(the card's record, "")`; `(None, "")` on a deployment that keeps none, whose tracker's word
    is all there is; `(None, why)` when there is one and it could not be read."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.lifecycle import record

    try:
        sink = record.keyed_sink()
    except record.Unrecordable:
        return None, ""
    try:
        return record.read(sink, str(getattr(project, "name", "") or ""), canonical_ref(ref)), ""
    except Exception as exc:  # noqa: BLE001 — an unread record is said, never taken for an empty one
        log.warning("BEEVERFORGE_PREDECESSOR_UNREAD the record of %s could not be read (%s) — "
                    "what waits for it waits on", ref, str(exc)[:160])
        return None, "its record could not be read"


def of(project, ref: str, card, *, parts: Callable[[], list[str]] | None = None,
       read: Callable[[str], Verdict] | None = None) -> Verdict:
    """The verdict on `ref`, the predecessor whose ticket `card` was read. `parts` answers the cards
    it was split into and `read` the verdict on one of them; without them a split card is what the
    tracker says of it, withdrawn."""
    from beeverforge.lifecycle.ports import withdrawn
    from beeverforge.lifecycle.reading import a_stage_is_still_to_come

    closed = str(getattr(card, "state", None) or "open").lower() == "closed"
    history, unread = _history(project, ref)
    if unread:
        # AN OPEN CARD IS NOT DELIVERED whatever its record would add
        return Verdict(UNREAD, why=unread) if closed else Verdict(OPEN)
    if closed and withdrawn(card):
        try:
            split = _split_into(history) or (parts() if parts is not None else [])
        except Exception as exc:  # noqa: BLE001 — parts nobody could list are not "it has none"
            log.warning("BEEVERFORGE_PREDECESSOR_UNREAD the parts of %s could not be listed (%s) "
                        "— what waits for it waits on", ref, str(exc)[:160])
            return Verdict(UNREAD, why="the cards it was split into could not be read")
        return _every_part(split, read) if split and read is not None else Verdict(WITHDRAWN)
    if history is not None and a_stage_is_still_to_come(history):
        return Verdict(MERGED)
    if closed or _recorded_as_delivered(history):
        # …or delivered on its record and still open on a tracker that refused the close
        # (`BEEVERFORGE_DELIVERED_CARD_NOT_CLOSED`)
        return Verdict(DELIVERED)
    return Verdict(OPEN)


def _every_part(parts: list[str], read: Callable[[str], Verdict]) -> Verdict:
    """A split card's verdict: the first of its parts that is not delivered answers for it."""
    for part in parts:
        found = read(part)
        if not found.delivered:
            return Verdict(found.kind, why=found.why, part=part)
    return Verdict(DELIVERED)


def _split_into(history) -> list[str]:
    """The parts the close of a split card names (`#4, #5`), or none."""
    for row in reversed(getattr(history, "rows", ()) or ()):
        split = (getattr(row, "facts", None) or {}).get("split_into")
        if split:
            return [part.strip() for part in str(split).split(",") if part.strip()]
    return []


def _recorded_as_delivered(history) -> bool:
    move = getattr(history, "latest_move", None)
    return move is not None and str(getattr(move, "after", "") or "") == DELIVERED


def read(project, ref: str, *, tracker, not_found: Callable[[Exception], bool],
         card=None, _depth: int = 0) -> tuple[Verdict, object | None]:
    """`(the verdict on `ref`, its ticket)`, asking the tracker for what the caller does not hold.
    NEVER RAISES: a card that cannot be asked about is `UNREAD`, and one the tracker does not know
    is `MISSING` — two answers, because only the second says anything about the card."""
    if card is None:
        try:
            card = tracker.get_ticket(ref)
        except Exception as exc:  # noqa: BLE001 — told apart by what it says
            if not_found(exc):
                return Verdict(MISSING), None
            log.warning("BEEVERFORGE_PICKUP_WAIT_UNREAD the card %s a wait names could not be read "
                        "(%s): what waits for it does not start this tick, and it is not called "
                        "dead", ref, str(exc)[:160])
            return Verdict(UNREAD, why="it could not be read"), None
    if card is None:
        return Verdict(MISSING), None

    held: dict[str, object] = {}     # the tickets `parts` read to tell a part from a sub-issue

    def parts() -> list[str]:
        """The cards split from `ref`, of the ones the tracker links to it: those whose title says
        so (#1147). One that could not be read raises, which is no verdict (`of`); one the tracker
        no longer knows counts only beside a part that was read — alone it says nothing of a
        split."""
        from beeverforge.contracts.refs import canonical_ref, split_parent_of

        asked = TRACKER.ask(tracker, "children_of")
        me, split, gone = canonical_ref(ref), [], []
        for child in ([str(c) for c in asked(ref) or []] if callable(asked) else []):
            try:
                held[child] = tracker.get_ticket(child)
            except Exception as exc:  # noqa: BLE001 — told apart by what it says
                if not not_found(exc):
                    raise
                gone.append(child)
                continue
            if split_parent_of(getattr(held[child], "title", "")) == me:
                split.append(child)
            else:
                held.pop(child)
        return [*split, *gone] if split else []

    if _depth + 1 >= SPLIT_DEPTH:      # as far as a split is followed: the card's own close answers
        log.warning("%s was split %d times in a row, as far as a split is followed (SPLIT_DEPTH): "
                    "its own close answers", ref, SPLIT_DEPTH)
        return of(project, ref, card), card
    return of(project, ref, card, parts=parts, read=lambda part: read(
        project, part, tracker=tracker, not_found=not_found, card=held.get(part),
        _depth=_depth + 1)[0]), card


def not_found(exc: Exception) -> bool:
    """Whether a read of a card failed because the tracker has no such card — and not because it
    could not be asked just now (a rate limit, a network error), which says nothing about it."""
    if isinstance(exc, (LookupError, FileNotFoundError)):
        return True
    said = str(exc).lower()
    return any(w in said for w in ("not found", "could not resolve", "404", "no such"))


def closed_and_still_to_come(project, tickets, queued) -> list[str]:
    """Of a board read (`triage.Ticket`s), the cards the `queued` cards wait for that the tracker
    shows closed and the pickup still holds them by: merged with a deploy still to come, or with a
    record that could not be read. So the queue gives no number to a card that will not start. Only
    the cards somebody waits for are asked about, and nothing but the factory's own record is."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.runtime.waits import waits_of

    waited = {canonical_ref(d).upper() for card in queued for d in waits_of(card)}
    return [str(t.number) for t in tickets or ()
            if canonical_ref(str(t.number)).upper() in waited
            and str(t.state or "open").lower() == "closed"
            and of(project, str(t.number), t).kind in (MERGED, UNREAD)]


__all__ = ["A_PERSON_ENDS", "DELIVERED", "MERGED", "MISSING", "OPEN", "SPLIT_DEPTH", "UNREAD",
           "WITHDRAWN", "Verdict", "closed_and_still_to_come", "not_found", "of", "read"]
