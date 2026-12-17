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
from dataclasses import dataclass, field

from beeverforge.contracts.labels import label_key, labels_of
from beeverforge.contracts.refs import canonical_ref, ref_label, ref_sort_key, split_parent_of
from beeverforge.runtime import circles
from beeverforge.runtime.waits import waits_of

__all__ = ["Place", "carries_any", "held_back", "label_key", "labels_of", "lacking_a_label",
           "ordered", "places", "rank", "said", "said_needs_label", "said_required",
           "start_order", "undelivered_of", "waits_in_column"]


def carries_any(labels: Iterable[object], required: Sequence[str]) -> bool:
    """Whether a card carrying `labels` may be picked up under `Project.pickup_requires_any`: it
    carries at least one of `required`, matched as `rank` matches. An empty `required` admits every
    card. A HOLD AND NEVER AN ORDER: it answers yes or no, and the order of the cards is not its."""
    keys = {label_key(x) for x in required}
    keys.discard("")
    return not keys or any(label_key(x) in keys for x in labels)


def said_needs_label(required: Sequence[str]) -> str:
    """Why the pickup leaves a card in its column — the words its log says of a card that carries
    none of `required` (`BEEVERFORGE_PICKUP_HELD`), and every reader of the queue says of a card it
    gives no number for that reason."""
    return (f"carries none of pickup_requires_any ({', '.join(str(x) for x in required)}) — it "
            "stays in the pickup column until a person labels it")


def lacking_a_label(column: Iterable[tuple[str, Sequence[str]]],
                    required: Sequence[str]) -> dict[str, tuple[str, ...]]:
    """`{ref: required}` for each card of `column` — `(ref, labels)` as the pickup reads it — that
    carries none of `required` (`carries_any`): the cards the pickup holds back. Empty when nothing
    is required."""
    wanted = tuple(str(x) for x in required)
    if not [x for x in wanted if label_key(x)]:
        return {}
    return {str(ref): wanted for ref, labels in column if not carries_any(labels, wanted)}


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


def _key(ref: object) -> str:
    return canonical_ref(ref).upper()


def waits_in_column(refs: Sequence[str], read: Mapping[str, object]) -> dict[str, list[str]]:
    """What each card of the column `refs` must not go before, among the column: the cards its
    `depends_on` names, and the parts of its own split (`[auto-split of #N]`) created before it.
    `read` holds the cards as the tracker answered them; a card it lacks waits for nothing here."""
    here = {_key(ref): ref for ref in refs}
    waits: dict[str, list[str]] = {}
    parts: dict[str, list[str]] = {}
    for ref in refs:
        ticket = read.get(ref)
        waits[ref] = [here[_key(d)] for d in (getattr(ticket, "depends_on", None) or [])
                      if _key(d) in here]
        parent = split_parent_of(getattr(ticket, "title", ""))
        if parent:
            parts.setdefault(parent, []).append(ref)
    for siblings in parts.values():
        earlier: list[str] = []
        for ref in sorted(siblings, key=ref_sort_key):
            waits[ref] = [*waits[ref], *earlier]
            earlier.append(ref)
    return waits


def start_order(column: Sequence[tuple[str, Sequence[str]]], priority: Sequence[str],
                read: Mapping[str, object]) -> list[str]:
    """THE ORDER THE CARDS OF THE PICKUP COLUMN WILL START IN — the one answer every reader of the
    queue gives: the pickup itself, the board read's `position`, the Tech Lead's queue, the product
    owner role's board and the asks to reorder ("before" and "after" mean this order).

    `column` is the pickup column as the pickup reads it, `(ref, labels)` in board order; `read`
    the cards. A card never goes before a card of the column it waits for, which is the order the
    pickup's holds make real on a project with no `pickup_priority` too: a card waiting for a later
    card of the column is not started before it."""
    refs = [ref for ref, _ in column]
    return ordered(column, priority, waits_on=waits_in_column(refs, read))


@dataclass(frozen=True)
class Place:
    """Where one queued card stands: `position` is its number in the order cards will start in
    (1 starts next), or None for a card that waits — and then `held_by` names, as the card wrote
    them, the cards still open it waits for."""

    ref: str
    position: int | None
    held_by: tuple[str, ...] = ()
    #: THE LABELS IT CARRIES NONE OF (`pickup_requires_any`), for a card the pickup holds back in
    #: its column until a person labels it: it has no number either, because it does not start
    #: (`said_needs_label` says why, in the pickup's own words)
    needs_label: tuple[str, ...] = ()
    #: THE CIRCLE OF WAITS the card is in, or waits on, card by card and back to the first
    #: (`circles.ahead_of`): it starts only once a person corrects one of them
    circle: tuple[str, ...] = ()
    #: THE CARDS IT WAITS FOR THAT ARE CLOSED AND WERE NOT DELIVERED, as it wrote them: it has no
    #: number and none is coming by itself — a person says what it waits for (`predecessors`)
    undelivered: tuple[str, ...] = ()
    #: WHY A START DOOR WILL TURN IT AWAY AS IT IS (`runtime/startable.py`: refused by the start
    #: check and unchanged since, awaiting refinement) — `""` for none. It has no number: it will
    #: not start where it stands, and a number said it would start next
    turned_away: str = ""
    #: the reasons it was said from (`startable.Turned`), so a reader says it again in its own
    #: reader's language (`startable.said_again`)
    turned_why: tuple = field(default=(), compare=False)


def undelivered_of(tickets) -> list[str]:
    """The cards of a board read (`triage.Ticket`s) that are closed and were not delivered, what a
    card that waits for one is held by: a split one counts by its parts
    (`triage.delivered_numbers`). A card the read does not hold is not here: nothing is known of
    it, and the pickup, which asks for it by name, says so on the card that waits."""
    from beeverforge.lifecycle.ports import withdrawn
    from beeverforge.product.triage import delivered_numbers

    tickets = list(tickets or ())
    if all(str(t.state or "open").lower() != "closed" for t in tickets):
        return []
    got = delivered_numbers(tickets)
    split = {split_parent_of(getattr(t, "title", "")) for t in tickets}
    return [str(t.number) for t in tickets
            if str(t.state or "open").lower() == "closed" and str(t.number) not in got
            and (withdrawn(t) or str(t.number) in split)]


def places(order: Sequence[str], read: Mapping[str, object], *,
           open_elsewhere: Iterable[object] = (), undelivered: Iterable[object] = (),
           needs_label: Mapping[str, Sequence[str]] | None = None,
           turned_away: Mapping[str, str] | None = None) -> dict[str, Place]:
    """`{ref: Place}` for the queue `order` (`start_order`'s answer), numbered from 1 in that order
    and skipping every card that waits.

    A CARD WAITS AS THE PICKUP HOLDS IT (`activities._not_while_a_prerequisite_is_open`): its
    `depends_on` names a card still in the column, or a card still open elsewhere on the board
    (`open_elsewhere`: being built, in review, parked, in the backlog), or one closed without
    delivery (`undelivered`, `undelivered_of`'s answer), which is named as that too. A card
    delivered holds nothing, and so does a value that is not a card reference (`waits.waits_of`).
    Cards that wait on each other all wait, as the pickup holds them, with their `circle` said.

    A NUMBER MEANS "STARTS IN THAT PLACE": a card the pickup holds back for carrying none of the
    project's `pickup_requires_any` (`needs_label`, `lacking_a_label`'s answer) has none, and says
    which labels it lacks. It stays in the order, as it stays in the column, so a card that waits
    for it is held by it, as the pickup holds it. Nor has a card a start door will turn away as it
    is (`turned_away`, `{ref: why}` from `startable.turned_away`): it says why instead."""
    in_column = {_key(ref): ref for ref in order}
    graph = {_key(ref): [_key(d) for d in waits_of(read.get(ref))] for ref in order}
    closed = {_key(ref) for ref in undelivered} - set(in_column)
    elsewhere = ({_key(ref) for ref in open_elsewhere} | closed) - set(in_column)

    out: dict[str, Place] = {}
    number = 0
    for ref in order:
        written = waits_of(read.get(ref))
        held = tuple(dict.fromkeys(
            d for d in written if _key(d) in in_column or _key(d) in elsewhere))
        lacks = tuple((needs_label or {}).get(ref, ()) or ())
        given = (turned_away or {}).get(ref, "") or ""
        turned = str(given)
        if held or lacks or turned:
            circle = tuple(ref_label(in_column.get(d, d)) for d in circles.ahead_of(
                graph, _key(ref)))
            out[ref] = Place(ref=ref, position=None, held_by=held, needs_label=lacks,
                             circle=circle, turned_away=turned,
                             turned_why=tuple(getattr(given, "whys", ()) or ()),
                             undelivered=tuple(d for d in held if _key(d) in closed))
        else:
            number += 1
            out[ref] = Place(ref=ref, position=number)
    return out
