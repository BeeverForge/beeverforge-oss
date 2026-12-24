"""A card's job began, written on the card's record (`picked_up`, ADR-0055 as amended 2026-12-13).

THE STORY OF A CARD THAT OPENS NO PULL REQUEST SAID ITS START WAS NOT RECORDED, and it was right:
nothing recorded one. The start was read off the first trace a run leaves — a pull request, a park,
a question — and a card that delivers a document leaves none of them before its delivery.

ONE FUNCTION, CALLED WHERE A JOB BEGINS: the worker's activity, whichever box runs it, and the
attended driver. Through the card's door, so the row is kept like every other, once per `event_id`.

WHO, OR WHAT, STARTED IT (`started_by`). Seen on a deployment: a chain of cards, each waiting for
the one before, started as it should, and the record named nobody who could be asked why. A card
that waited for others starts by the platform's start rule once they are delivered, and its record
says so, naming them. A card a person queued starts in that person's name, as its authorisation
records it. Only a card nobody queued starts by the factory.
"""

from __future__ import annotations

import logging

log = logging.getLogger("beeverforge.lifecycle.started")

#: Who a start is recorded by when nobody queued the card: the factory took it.
BY = "the factory"
#: What a start is recorded by when the card waited for others and each was delivered.
BY_THE_RULE = "the start rule, once {cards}, which it waited for, {were} delivered"


def started_by(project, card: str, *, tracker=None) -> str:
    """WHO, OR WHAT, STARTED `card` (see the module): `BY_THE_RULE` naming the cards it waited
    for, when each of them is delivered (`predecessors`); else who queued it, as its authorisation
    records it (`authorised.standing`); else `BY`. NEVER RAISES: what could not be read is said in
    the log by name, and the start is then recorded by the next answer down."""
    from beeverforge.contracts.refs import ref_label
    from beeverforge.runtime import authorised, predecessors, waits

    name = str(getattr(project, "name", "") or "?")
    try:
        if tracker is None:
            from beeverforge.adapters.tracker.registry import build_tracker

            tracker = build_tracker(project)
        waited = waits.waits_of(tracker.get_ticket(str(card)))
        if waited and all(predecessors.read(project, ref, tracker=tracker,
                                            not_found=predecessors.not_found)[0].delivered
                          for ref in waited):
            return BY_THE_RULE.format(cards=", ".join(ref_label(r) for r in waited),
                                      were="was" if len(waited) == 1 else "were")
    except Exception as exc:  # noqa: BLE001 — the start is still recorded, by who queued it
        log.warning("BEEVERFORGE_CARD_START_CAUSE_UNREAD project=%s card=%s — what it waited for "
                    "could not be read (%s)", name, card, str(exc)[:160])
    try:
        found = authorised.standing(project, str(card))
    except Exception as exc:  # noqa: BLE001 — the start is still recorded, by the factory
        log.warning("BEEVERFORGE_CARD_START_CAUSE_UNREAD project=%s card=%s — who queued it could "
                    "not be read (%s)", name, card, str(exc)[:160])
        found = None
    return str(found.by) if found is not None and found.by else BY


def record_start(project, card: str, *, event_id: str = "", tracker=None, by: str = "") -> bool:
    """Record that a job began on `card`, and say whether it is on the record. NEVER RAISES, AND
    NEVER STOPS A RUN: a start the door refused or could not write is said in the log by name, and
    the story of that card then says it is not recorded.

    NO BOARD IS READ (`columns={}`): a start moves nothing, and where the card is is the box's
    progress marks' to write. The tracker is asked for the card alone. `by` is who started it when
    the caller read it already (`started_by`), else it is read here."""
    from beeverforge.lifecycle import lane_prediction
    from beeverforge.lifecycle.card import transition
    from beeverforge.lifecycle.table import CardEvent

    name = str(getattr(project, "name", "") or "?")
    predicted = lane_prediction.prediction_facts(project, str(card), tracker=tracker)
    try:
        moved = transition(project, str(card), CardEvent.PICKED_UP,
                           by=by or started_by(project, card, tracker=tracker),
                           facts={"note": "", **predicted},
                           event_id=event_id, tracker=tracker, board=None, columns={},
                           publish=False)
    except Exception as exc:  # noqa: BLE001 — the run goes on; its start is said unrecorded
        log.warning("BEEVERFORGE_CARD_START_UNRECORDED project=%s card=%s — %s", name, card,
                    str(exc)[:160])
        return False
    if moved.refused:
        log.warning("BEEVERFORGE_CARD_START_UNRECORDED project=%s card=%s — %s", name, card,
                    moved.refused[:160])
        return False
    return moved.recorded
