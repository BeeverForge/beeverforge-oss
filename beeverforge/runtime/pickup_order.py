"""The order a project takes its TO-DO cards in, when it names labels to take first.

A project picks up its pickup column in board order. `Project.pickup_priority` is an ordered list
of labels, empty by default: with one, a card ranks by the first label of the list it carries — of
several listed labels the highest wins — every card with none of them comes after every card with
one, and board order breaks every tie. Labels match without regard to case or surrounding space,
because the same label is typed `Urgent`, `urgent ` and `URGENT` by three people on one board.

NO SLOT IS RESERVED AND NO JOB IS INTERRUPTED. The order decides which card takes the next slot
that frees, and nothing else: an urgent card waits for a running job to end like any other card.

AND IT NEVER JUMPS AN ORDER THE CARDS THEMSELVES DECLARE. A card that waits on another card of the
same column (`depends_on` in its front matter, which is also how a split writes the order of its
parts) is never put ahead of it; the card it waits on rises WITH it instead, so an urgent card
pulls its prerequisite forward rather than being held behind every other card. The parts of one
split (`[auto-split of #N]`) keep their own order the same way, whatever their labels.

A CARD THAT DOES NOT START HOLDS THE CARDS THAT WAIT ON IT (`held_back`). The order is over the
whole column, and a scan does not start every card of it: a repository's box gate holds its cards.
A card that waits on a card held that way stays in the column with it, because started now it
would have gone before the card it waits on.

WHAT THIS IS NOT: a wait for the other card to FINISH. Only cards waiting in the same column are
ordered and held here. A card whose prerequisite has left the column because its job started, or
that waits on a card running or parked as a job, is held by the scan before this runs
(`activities._not_while_a_prerequisite_is_open`, #874), on a floor of one slot or of several, with
this setting or without it.

Pure functions over what one column read already returned: nothing here reads a board.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from beeverforge.contracts.labels import label_key, labels_of

__all__ = ["carries_any", "held_back", "label_key", "labels_of", "ordered", "rank", "said",
           "said_required"]


def carries_any(labels: Iterable[object], required: Sequence[str]) -> bool:
    """Whether a card carrying `labels` may be picked up under `Project.pickup_requires_any`: it
    carries at least one of `required`, matched as `rank` matches. An empty `required` admits every
    card. A HOLD AND NEVER AN ORDER: it answers yes or no, and the order of the cards is not its."""
    keys = {label_key(x) for x in required}
    keys.discard("")
    return not keys or any(label_key(x) in keys for x in labels)


def said_required(labels: Sequence[str]) -> str:
    """The pickup requirement in one phrase — what the row answers and `doctor` prints."""
    if not labels:
        return "every card, whatever its labels"
    return ("only cards labelled " + " or ".join(repr(str(x)) for x in labels)
            + "; the others stay in the column")


def rank(labels: Iterable[object], priority: Sequence[str]) -> int:
    """Where a card carrying `labels` stands: the index in `priority` of the highest listed label
    it carries, or `len(priority)` — after every listed one — when it carries none."""
    keys = [label_key(p) for p in priority]
    carried = {label_key(x) for x in labels}
    return next((i for i, key in enumerate(keys) if key in carried), len(keys))


def said(labels: Sequence[str]) -> str:
    """The pickup order in one phrase — what the row answers and `doctor` prints."""
    if not labels:
        return "in board order"
    return ("cards labelled " + ", then ".join(repr(str(x)) for x in labels)
            + " first, then the rest — board order within each")


def ordered(queue: Sequence[tuple[str, Sequence[str]]], priority: Sequence[str], *,
            waits_on: Mapping[str, Iterable[str]] | None = None) -> list[str]:
    """The refs of `queue` — `(ref, labels)` in board order — in the order pickup takes them.

    `waits_on` maps a ref to the refs it must not go before; one that is not in `queue` is not an
    ordering here (it is not waiting in this column). A cycle of waits — which a person can write —
    is not an order anybody can keep, so the cards in it are taken in board order rather than
    never."""
    refs = [ref for ref, _ in queue]
    at = {ref: i for i, ref in enumerate(refs)}
    waits = {ref: [d for d in dict.fromkeys((waits_on or {}).get(ref, ())) if d in at and d != ref]
             for ref in refs}
    # A PREREQUISITE RISES WITH THE CARD THAT WAITS ON IT, as far as the chain goes: bounded by
    # the number of cards, which is the longest chain there can be.
    standing = {ref: rank(labels, priority) for ref, labels in queue}
    for _ in range(len(refs)):
        moved = False
        for ref in refs:
            for before in waits[ref]:
                if standing[ref] < standing[before]:
                    standing[before], moved = standing[ref], True
        if not moved:
            break
    out: list[str] = []
    taken: set[str] = set()
    left = list(refs)
    while left:
        ready = [ref for ref in left if all(d in taken for d in waits[ref])]
        if not ready:
            out.extend(left)  # a cycle: board order for what is left in it
            break
        pick = min(ready, key=lambda ref: (standing[ref], at[ref]))
        out.append(pick)
        taken.add(pick)
        left.remove(pick)
    return out


def held_back(order: Sequence[str], admitted: Iterable[str], *,
              waits_on: Mapping[str, Iterable[str]] | None = None) -> dict[str, str]:
    """The cards of `admitted` that must not start this scan, each with the card it waits for.

    `order` is the whole column as `ordered` answered it, `admitted` the cards of it the scan
    would start, and `waits_on` what `ordered` was given. A card is held back when a card it waits
    on stands AHEAD of it in `order` and does not start: one the scan did not admit, or one held
    back here, so the hold runs down a chain of waits.

    AHEAD IN `order`, not every card it names: `ordered` takes a cycle of waits in board order, and
    a card held by a card that comes after it would never start."""
    at = {ref: i for i, ref in enumerate(order)}
    chosen = set(admitted)
    starts: set[str] = set()
    held: dict[str, str] = {}
    for ref in order:
        if ref not in chosen:
            continue
        before = next((d for d in (waits_on or {}).get(ref, ())
                       if d in at and at[d] < at[ref] and d not in starts), None)
        if before is None:
            starts.add(ref)
        else:
            held[ref] = before
    return held
