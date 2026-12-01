"""What was filed for each requirement: the cards that cite it, and how many fronts were not (#488).

The Requirements tab used to paste the last breakdown's sentences onto a requirement's row —
hundreds of words of "was not opened, so I held …" — when what a person reading the list needs is
counts: "4 cards: #4 in progress, #5 queued, 2 not filed". The breakdown's report stays in the
conversation that asked for it.

A PURE GROUPING, kept out of the action layer so it is testable without it, and out of `unfiled`,
whose responsibility is the ledger loop of fronts left out. Which requirement a card executes is
`module._cited_requirement`, the one reader of a card's citation.
"""

from __future__ import annotations


def _ref(number: str) -> str:
    """A card's reference as a person reads it: `#4` for a numbered tracker, the key for Jira."""
    text = str(number or "")
    return f"#{text}" if text.isdigit() else text


def filed_for(tickets, stages: dict[str, str],
              not_filed: dict[int, int]) -> dict[int, dict]:
    """`{requirement number: {"cards": [{"ref", "stage", "closed"}], "not_filed": int}}` for every
    requirement a card cites or a breakdown left fronts out of. `stages` maps a column as the board
    spells it to the platform's neutral key (`board.stages_for`); an unknown column is `""`."""
    from beeverforge.product.module import _cited_requirement

    out: dict[int, dict] = {}
    for t in tickets or ():
        number = _cited_requirement(t.body)
        if number is None:
            continue
        out.setdefault(number, {"cards": [], "not_filed": 0})["cards"].append(
            {"ref": _ref(t.number), "stage": stages.get(t.column, ""),
             "closed": t.state == "closed"})
    for number, count in (not_filed or {}).items():
        out.setdefault(number, {"cards": [], "not_filed": 0})["not_filed"] = count
    return out
