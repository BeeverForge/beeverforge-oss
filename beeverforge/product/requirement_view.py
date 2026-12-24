"""One requirement, read whole, for the page that draws it (the panel's requirement view).

Composed from what the product already keeps, with no store of its own: the requirement's file
(`corpus.Requirement` and its body), the decision register in that body, the board's cards that
execute it, and the documents whose usage lists it (`documents_view`).

WHETHER A CRITERION IS MET is read from the cards' delivery, and said as three things, never two:
`True` when a card that carries the criterion (`authoring.norm_criterion`) was delivered
(`triage.delivered_numbers` — closed is not delivered); `False` when cards carry it and none was
delivered yet; `None` when no card carries it, or the board could not be read — nobody knows.
"""

from __future__ import annotations

import re

from beeverforge.product.corpus import (
    _bullets,
    _section,
    answered_questions,
    as_written,
    decision_cells,
    open_questions,
)

#: What one read carries of each list.
MAX_ITEMS = 200


def _ref(number: str) -> str:
    text = str(number or "")
    return f"#{text}" if text.isdigit() else text


def _criteria(body: str) -> list[str]:
    from beeverforge.product.authoring import must_be_true

    return must_be_true(body)[:MAX_ITEMS]


def cards_of(number: int, tickets, stages: dict[str, str]) -> list[dict]:
    """The cards that execute requirement `number`: `{ref, title, stage, closed}`."""
    from beeverforge.product.module import _cited_requirement

    return [{"ref": _ref(t.number), "title": str(t.title or ""),
             "stage": stages.get(t.column, ""), "closed": t.state == "closed"}
            for t in tickets or ()
            if _cited_requirement(getattr(t, "body", "") or "") == number][:MAX_ITEMS]


def met(criteria: list[str], number: int, tickets) -> list[bool | None]:
    """Whether each of `criteria` is met by the delivery of the cards that execute `number` — see
    the module. `tickets` is None for a board that could not be read: every answer is None."""
    if tickets is None:
        return [None] * len(criteria)
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.product.authoring import norm_criterion
    from beeverforge.product.module import _cited_requirement
    from beeverforge.product.triage import delivered_numbers

    delivered = delivered_numbers(list(tickets))
    carried: dict[str, bool] = {}
    for t in tickets:
        if _cited_requirement(getattr(t, "body", "") or "") != number:
            continue
        for c in parse_ticket_body(id="", title="", body=t.body or "", repo="").acceptance_criteria:
            key = norm_criterion(c.text)
            carried[key] = carried.get(key, False) or t.number in delivered
    return [carried.get(norm_criterion(c)) for c in criteria]


def promise(body: str) -> str:
    """What a requirement promises, as recorded: its `Why`, on one line, or "" when none is."""
    why = re.sub(r"\s*\n\s*", " ", as_written(_section(body, "Why"))).strip()
    return "" if why == "(not stated)" else why


def read(requirement, *, tickets, stages: dict[str, str], documents: list[dict],
         gaps: list[str]) -> dict:
    """The requirement `requirement` (a `corpus.Requirement`) as the page draws it. `tickets` is
    the board's, or None when it could not be read (`cards` is then None, and `gaps` says so)."""
    body = str(requirement.body or "")
    criteria = _criteria(body)
    decisions = [{"date": day, "who": who, "text": said}
                 for day, said, who in decision_cells(body)][:MAX_ITEMS]
    return {
        "number": int(requirement.number), "title": str(requirement.title or ""),
        "status": str(requirement.status), "slug": str(requirement.slug),
        "path": str(requirement.path),
        "why": promise(body),
        "criteria": [{"text": c, "met": m}
                     for c, m in zip(criteria, met(criteria, int(requirement.number), tickets),
                                     strict=True)],
        "out_of_scope": [b for b in _bullets(_section(body, "Out of scope"))
                         if b not in ("(nothing stated)",)][:MAX_ITEMS],
        "decisions": decisions,
        # AN ANSWERED QUESTION IS NOT AN OPEN ONE: it moved to its own section when a decision
        # answered it, and is read from there, with the pointer to the register
        "questions": open_questions(body)[:MAX_ITEMS],
        "answered_questions": answered_questions(body)[:MAX_ITEMS],
        "affects": [a for a in requirement.affects if a != "(not stated)"][:MAX_ITEMS],
        "cards": None if tickets is None else cards_of(int(requirement.number), tickets, stages),
        "documents": list(documents),
        "asked_by": str(requirement.asked_by or ""), "date": str(requirement.date or ""),
        "superseded_by": requirement.superseded_by,
        "dropped_reason": str(requirement.dropped_reason or ""),
        "gaps": list(gaps),
    }


__all__ = ["promise", "read", "met", "cards_of"]
