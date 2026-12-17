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


def _ref(number: str) -> str:
    """A card's reference as a person reads it: `#4` for a numbered tracker, the key for Jira."""
    text = str(number or "")
    return f"#{text}" if text.isdigit() else text


def nothing_filed(cards: list | None) -> dict:
    """The entry of a requirement no card cites and no breakdown left a front out of. `cards` is
    `[]`, or `None` when the board could not be read."""
    return {"cards": cards, "not_filed": 0, "left_out": []}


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
