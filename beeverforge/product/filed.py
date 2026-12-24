"""What was filed for each requirement: the cards that cite it, and how many fronts were not (#488).

The Requirements tab used to paste the last breakdown's sentences onto a requirement's row —
hundreds of words of "was not opened, so I held …" — when what a person reading the list needs is
counts: "4 cards: #4 in progress, #5 queued, 2 not filed". The breakdown's report stays in the
conversation that asked for it. WHY A FRONT WAS NOT FILED stays reachable all the same: each one
travels with its whole title and its short cause (`unfiled.left_out`), which the row shows in a
disclosure — a breakdown asked from the panel has no conversation to go back to.

A PURE GROUPING, kept out of the action layer so it is testable without it, and out of `unfiled`,
whose responsibility is the ledger loop of fronts left out. Which requirement a card executes is
`module._cited_requirement`, the one reader of a card's citation.
"""

from __future__ import annotations

import logging


def _ref(number: str) -> str:
    """A card's reference as a person reads it: `#4` for a numbered tracker, the key for Jira."""
    text = str(number or "")
    return f"#{text}" if text.isdigit() else text


def nothing_filed(cards: list | None) -> dict:
    """The entry of a requirement no card cites and no breakdown left a front out of. `cards` is
    `[]`, or `None` when the board could not be read."""
    return {"cards": cards, "not_filed": 0, "left_out": []}


def filed_by_requirement(project, *,
                         read: tuple[list, str] | None = None) -> tuple[dict[int, dict], dict]:
    """What was filed for each requirement (#488) — the cards citing it, from the board, and the
    fronts its last breakdown left out (#564), from the ledger — and the row of a requirement
    with neither. COUNTS, NEVER THE BREAKDOWN'S SENTENCES. Read by the product's live read and by
    its publication (`observability/requirements_publication.py`), so the two cannot disagree.

    A board or a ledger that cannot be read costs its own column, never the list: the cards come
    back as `None` (the page says they could not be read), the fronts left out as none."""
    from beeverforge.product import board, unfiled

    try:
        left_out = unfiled.left_out(project)
    except Exception:  # noqa: BLE001 — the list stands without the not-filed counts, said
        logging.getLogger("beeverforge.product").warning(
            "the fronts not filed for %s could not be read", getattr(project, "name", "?"),
            exc_info=True)
        left_out = {}
    try:
        outcomes = unfiled.outcomes(project)
    except Exception:  # noqa: BLE001 — the list stands without what became of the parts, said
        logging.getLogger("beeverforge.product").warning(
            "what became of the missing parts of %s could not be read",
            getattr(project, "name", "?"), exc_info=True)
        outcomes = {}
    tickets, stages = None, {}
    try:
        # `read` IS THE CALLER'S WHOLE BOARD, `(tickets, error)`, when it already holds one (#948):
        # the live list reads it once for this and for the corpus's findings
        read, error = read if read is not None else board.read_board(project, limit=0)
        if error:
            # A READ WITH SOME TICKETS AND AN ERROR IS NOT THE BOARD: showing it as the full
            # list of each requirement's cards would read as complete, so it is null instead
            # (`_the_whole_board`, catalog.py). THE BOARD'S OWN SENTENCE IS THE LOG LINE: a
            # project that names no tracker answers this on every load, and raising it to log it
            # wrote a traceback each time
            logging.getLogger("beeverforge.product").warning(
                "the board of %s could not be read, so each requirement's cards are left out of "
                "the list: %s", getattr(project, "name", "?"), error)
        else:
            stages = board.stages_for(project, read) if read else {}
            tickets = read
    except Exception:  # noqa: BLE001 — the list stands without the cards, said
        logging.getLogger("beeverforge.product").warning(
            "the board of %s could not be read, so each requirement's cards are left out of the "
            "list", getattr(project, "name", "?"), exc_info=True)
        tickets, stages = None, {}
    return (filed_for(tickets, stages, left_out, outcomes),
            nothing_filed(None if tickets is None else []))


def filed_for(tickets, stages: dict[str, str],
              left_out: dict[int, list[dict[str, str]]],
              outcomes: dict[int, list[dict[str, str]]] | None = None) -> dict[int, dict]:
    """`{requirement number: {"cards": [{"ref", "title", "stage", "closed"}], "not_filed": int,
    "left_out": [{"front", "why"}]}}` for every requirement a card cites or a breakdown left fronts
    out of. `stages` maps a column as the board spells it to the platform's neutral key
    (`board.stages_for`); an unknown column is `""`. `left_out` is `unfiled.left_out`'s: one entry
    per front not filed, so `not_filed` is its length and the two cannot disagree. `outcomes` is
    `unfiled.outcomes`: what became of each part recorded as missing (filed, covered by which card
    and its criterion, not filed and why, not answered for), listed under `"outcomes"` for a
    requirement that has some.

    `tickets` IS `None` FOR A BOARD THAT COULD NOT BE READ, and then no entry says `[]`: a
    requirement whose breakdown left fronts out keeps them, beside cards nobody read."""
    from beeverforge.product.module import _cited_requirement

    out: dict[int, dict] = {}
    for t in tickets or ():
        number = _cited_requirement(t.body)
        if number is None:
            continue
        out.setdefault(number, nothing_filed([]))["cards"].append(
            {"ref": _ref(t.number), "title": str(t.title or ""),
             "stage": stages.get(t.column, ""),
             "closed": t.state == "closed"})
    for number, fronts in (left_out or {}).items():
        entry = out.setdefault(number, nothing_filed(None if tickets is None else []))
        entry["left_out"] = [dict(front) for front in fronts]
        entry["not_filed"] = len(entry["left_out"])
    for number, found in (outcomes or {}).items():
        entry = out.setdefault(number, nothing_filed([] if tickets is not None else None))
        entry["outcomes"] = [dict(o) for o in found]
    return out
