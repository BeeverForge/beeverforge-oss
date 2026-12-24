"""What the Tech Lead SEES of the whole factory, as facts it can open (S5(b), #1026).

Until now it saw one stopped card at a time, with that card's comments and verdicts. It did not see
the queue behind a stop, what each queued card waits for, which queued card would stop at its start,
or what the product had recorded (requirements, decisions, documents) -- so it answered "I do not
know" about things the record said. This module reads those and renders them as files for the pack
(`techlead/pack.py`), and gives the rounds (`techlead/watch.py`) the one verdict they need.

THE READINESS VERDICT ARRIVES THROUGH A SEAM, `queue_not_ready`. The check itself is
`beeverforge.product.readiness` (slice S1, written elsewhere). Where that module is absent the seam
answers `[]` -- "nothing is known to stop" -- and the queue file says the verdict was not asked, so
absence is never read as every card being ready.

NOTHING HERE RAISES. A fact that could not be read is a named gap in the pack's manifest, never an
empty section: an unreadable board is not an empty queue.
"""

from __future__ import annotations

import importlib
import logging
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("beeverforge.techlead")

#: Cards of the queue asked of the tracker ONE BY ONE — the first of it, which is what starts next.
#: The ones after it are read out of the board read the queue was found with: a queue is never cut,
#: because a card past the cut had no place on any surface, and was said not to be there.
QUEUE_CAP = 40

#: What of the product's record is mounted, by folder: the requirements (where its decisions are
#: written), its domain (facts and vocabulary) and its documents. NAMED, never "everything": the
#: docs repository may hold files nobody meant a chat to read.
_RECORD_DIRS = ("domain", "decisions", "documents")


@dataclass(frozen=True)
class NotReady:
    """A queued card the start check says cannot start."""

    ref: str
    title: str
    reason: str
    #: the kinds of problem that block it (`readiness.Problem.kind`), so a caller can tell what only
    #: a person can settle from what the card's writer can fix
    kinds: tuple[str, ...] = ()
    #: what each problem is about, as written (criteria, references, passages), in problem order
    about: tuple[tuple[str, ...], ...] = ()


# -- the seam ------------------------------------------------------------------------------------

def _readiness_module():
    """`beeverforge.product.readiness`, or None while that slice is not in this tree."""
    try:
        return importlib.import_module("beeverforge.product.readiness")
    except ModuleNotFoundError as exc:
        if exc.name != "beeverforge.product.readiness":
            raise
        return None


def _manifest_of(project, repo: str = ""):
    """The project's manifest from the worker's own synced checkout of its code repository — or of
    `repo`, another repository of its product, on that one's own default branch."""
    from beeverforge.adapters.forge.registry import clone_url_for, repo_of
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.loader import load_manifest, load_manifest_base_branch
    from beeverforge.runtime.card_repo import _checkout_key
    from beeverforge.runtime.repo_cache import RepoCache

    token = forge_token_for(project) or deployment_forge_token(project) or ""
    key = _checkout_key(project, repo) if repo else project.name
    path = RepoCache().sync(f"{key}-techlead-manifest",
                            clone_url_for(project, repo or repo_of(project), token=token),
                            "" if repo else load_manifest_base_branch(project, default=""))
    if path is None:
        raise RuntimeError("could not reach the repository to read its manifest")
    return load_manifest(project.model_copy(update={"repo_path": str(path)}))


def _product_reach(project):
    """`product_material.reaches(project)` -- the reach of each card asked, at the commit its run
    would be lent, on one read of the context repository -- or None when it could not be asked:
    said in the log, and the cards are then judged without the product's documents, as before."""
    from beeverforge.runtime import product_material

    try:
        return product_material.reaches(project)
    except Exception as exc:  # noqa: BLE001 -- the verdict stands without it
        log.warning("BEEVERFORGE_PRODUCT_REACH_UNREAD project=%s (%s) -- what a card cites of the "
                    "product's documents is not judged this time", getattr(project, "name", "?"),
                    str(exc)[:160])
        # A FAILURE TO ASK IS NOT A VERDICT: a project that names a context repository reads
        # everything within reach, rather than every card citing it as material nobody can open
        return (lambda _card: (lambda _ref: True)) if product_material.docs_repo_of(project) \
            else None


def _reach_of(per_card, card) -> dict:
    """The `product_reach` argument for `card`, `{}` when there is none to hand (the seam's check
    may be one written before it) or it could not be asked for this card (said in the log)."""
    if per_card is None:
        return {}
    try:
        return {"product_reach": per_card(card)}
    except Exception as exc:  # noqa: BLE001 -- the verdict stands without it
        log.warning("BEEVERFORGE_PRODUCT_REACH_UNREAD card=%s (%s) -- it is judged without it",
                    getattr(card, "id", "?"), str(exc)[:160])
        return {}


def _gates_by_repository(project, module) -> Callable[[object], list | None]:
    """The blocking gates a card's run would be held by, read once per repository: the project's,
    and for a card its board runs in another repository of the product, THAT one's (#1288) — the
    manifest the door before the lane reads, so this view and the door never differ. None when it
    could not be read, said in the log, and for a card no job of this board runs."""
    from beeverforge.runtime import card_repo

    known: dict[str, list | None] = {}

    def of(card) -> list | None:
        home = ""
        try:
            home = card_repo.runs_elsewhere(project, getattr(card, "belongs_to", None))
            if home not in known:
                known[home] = None
                if not home or card_repo.not_run_here(project, home) is None:
                    known[home] = module.gates_of(
                        _manifest_of(project, home) if home else _manifest_of(project))
        except Exception as exc:  # noqa: BLE001 -- see above
            known[home] = None
            log.warning("could not read the manifest of %s for its gates (%s) -- the queue is "
                        "judged without them", home or getattr(project, "name", "?"),
                        str(exc)[:160])
        return known[home]

    return of


def judge(project, cards, *, tracker=None, language: str | None = None,
          siblings=None, judged: set[str] | None = None) -> tuple[dict[str, NotReady | None], bool]:
    """`({ref: NotReady | None}, asked)` -- the start check of every one of `cards` (contract
    `Ticket`s): None for a card nothing blocks, a `NotReady` for one that cannot start.

    `asked` is False when the readiness module is absent: nothing is then known to stop, and the
    caller says the verdict was not asked, never that every card is ready. A card whose check
    raised is logged and LEFT OUT of the answer -- "could not ask" is not a verdict, and a false
    alarm here is a message to a person. `siblings` are the cards read as the card's neighbours (the
    queue, for a card about to join it); they default to `cards`.
    `tracker` is taken and not read since #1025: it read the state of the cards a criterion
    names, for a refusal that no longer exists — what a card waits for is its own decision.
    `judged`, when given, is filled with the refs whose verdict is CONCLUSIVE: a card the check
    blocked, or one it cleared with the project's gates known. A card whose check raised, or that
    was cleared without the gates (the manifest could not be read), is not in it: a caller that
    says "ready to start", or settles a conversation on "no longer blocked", must not read a round
    that could not judge as a round that cleared the card."""
    module = _readiness_module()
    if module is None:
        return {}, False
    blocking_kinds = getattr(module, "START_BLOCKS", frozenset())
    # THE PROJECT'S BLOCKING GATES, so a criterion no check can run is judged (a layout card in a
    # project with no browser gate). A manifest that cannot be read leaves them UNJUDGED (None),
    # said in the log -- never read as a project with no gates at all.
    gates_of = _gates_by_repository(project, module) if hasattr(module, "gates_of") else None
    around = list(siblings) if siblings is not None else list(cards or [])
    # THE PRODUCT'S DOCUMENTS ARE IN THE BUILDER'S REACH (builder-has-the-product): the same
    # question the start check asks -- of the tree each card's run would be lent, its pin else
    # the head -- so this view never says a card stops that the start lets run, nor the reverse.
    # Handed only when there is something to hand: the seam's check may be one written before it.
    product = _product_reach(project) if cards else None
    out: dict[str, NotReady | None] = {}
    for card in cards or []:
        try:
            gates = gates_of(card) if gates_of is not None else None
            found = module.readiness(card, around, gates=gates, builder_reach=None,
                                     **_reach_of(product, card))
            # WHAT STOPS THE START, AS THE DOOR READS IT: a problem a pattern read off the card's
            # prose is a suspicion there — the card is rehearsed, never refused for it
            # (`readiness.stops_the_start`) — so this view does not call it stopped either
            blocking = [p for p in found
                        if p.kind in blocking_kinds and not getattr(p, "inferred", False)]
            ref = str(card.id).lstrip("#")
            out[ref] = (NotReady(ref=ref, title=str(getattr(card, "title", "") or ""),
                                 reason=module.start_reason(blocking, language),
                                 kinds=tuple(p.kind for p in blocking),
                                 about=tuple(tuple(p.refs) for p in blocking))
                        if blocking else None)
            if judged is not None and (blocking or gates is not None
                                       or not hasattr(module, "gates_of")):
                judged.add(ref)
        except Exception as exc:  # noqa: BLE001 -- see the docstring
            log.warning("could not ask whether queued card %s is ready (%s) -- it is left out of "
                        "what will stop", getattr(card, "id", "?"), str(exc)[:160])
    return out, True


def queue_not_ready(project, cards, *, tracker=None, language: str | None = None,
                    judged: set[str] | None = None) -> list[NotReady]:
    """The queued `cards` (contract `Ticket`s) that fail the start check, with its sentence.

    `[]` when the readiness module is absent (`judge`); `judged` is filled as `judge` fills it."""
    verdicts, _asked = judge(project, cards, tracker=tracker, language=language, judged=judged)
    return [v for v in verdicts.values() if v is not None]


#: Cards of the backlog asked of the tracker ONE BY ONE before their start check; the ones after
#: them
#: are checked as the board read holds them. The check itself has no bound: a card past one was
#: "not checked" on the board of a project with more of them, for ever.
CHECKED_FROM_THE_TRACKER = 40


@dataclass(frozen=True)
class Checked:
    """The start check over cards of the backlog: `verdicts` the CONCLUSIVE ones alone (`judge`'s
    `judged`) — None for a card free to queue, else the `NotReady` — `cards` as they were read,
    `unread` the refs that could not be, `unjudged` the ones the check did not settle, and `asked`
    False when the check is not available here."""

    verdicts: dict[str, NotReady | None]
    cards: list
    unread: tuple[str, ...] = ()
    unjudged: tuple[str, ...] = ()
    asked: bool = True


def checked(project, tickets, refs, *, tracker=None, todo=(),
            language: str | None = None) -> Checked:
    """The start check of the backlog cards `refs` — THE ONE READING of "ready, and not approved"
    the board page and the product owner role's files give. Without a `tracker` every card is read
    out of `tickets`, the board read; with one, the first `CHECKED_FROM_THE_TRACKER` are asked of
    it. A card that could not be read or judged is named as that, never as ready."""
    from_the_read = _from_the_board(project, tickets)
    cards, unread = [], []
    for at, ref in enumerate(refs):
        fresh = tracker is not None and at < CHECKED_FROM_THE_TRACKER
        try:
            cards.append((tracker.get_ticket if fresh else from_the_read)(str(ref)))
        except Exception as exc:  # noqa: BLE001 -- a card that cannot be read is not checked
            unread.append(str(ref))
            log.info("could not read backlog card %s (%s)", ref, str(exc)[:120])
    judged: set[str] = set()
    verdicts, asked = judge(project, cards, tracker=tracker, language=language,
                            siblings=[*todo, *cards], judged=judged)
    return Checked({ref: v for ref, v in verdicts.items() if ref in judged}, cards,
                   unread=tuple(unread), unjudged=tuple(sorted(set(verdicts) - judged)),
                   asked=asked)


# -- the queue ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Queue:
    """The TO-DO queue IN THE ORDER ITS CARDS WILL START (`pickup_order.start_order`, the pickup's
    own): `cards` as contract Tickets, `places` each card's number in that order or what it waits
    for (`pickup_order.Place`), `why` what could not be read. `cards` is None when the queue could
    not be read at all — never an empty queue."""

    cards: list | None
    places: dict
    why: str = ""
    #: the pickup column's refs in the board's own order — where a move is placed (`column` is
    #: what the board ranks; the cards' order above is what that ranking starts)
    column: tuple[str, ...] = ()
    #: THE QUEUED CARDS THAT COULD NOT BE READ, by reference, in the column's order (the call of
    #: 2026-12-12): a card is never left out of a list for what could not be read of it — it is
    #: listed, and the list says what is not known about it (`render_queue`, `render_edges`)
    unread: tuple[str, ...] = ()
    #: A CARD OF ANOTHER REPOSITORY OF THE PRODUCT is keyed by the column's own ref
    #: (`acme/web#9`) in `places`, while the card itself answers `#9`: `{"9": "acme/web#9"}` for
    #: each such card whose bare number is unambiguous, so a reader that asks by the card's own
    #: id finds its place
    alias: dict = field(default_factory=dict)

    def place(self, ref) -> object | None:
        key = str(ref).strip().lstrip("#")
        found = self.places.get(key)
        return found if found is not None else self.places.get(self.alias.get(key, ""))


def _pickup_column(project, token) -> tuple[list[tuple[str, list[str]]] | None, str]:
    """`((ref, labels) of the pickup column in board order, "")` exactly as the pickup reads it
    (`activities.scan_todo`): the column the poller polls (`pickup_status` first), with each card's
    labels when the project names a `pickup_priority` or a `pickup_requires_any` — or `(None, why)`
    with no board to ask, and the caller then reads the board's column in the board read's
    order."""
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board.base import _polled_column, items_with_labels

    board = build_board(project, token=token)
    if board is None:
        return None, "this project has no board, so the queue has no order of its own"
    status = _polled_column(project, board)
    if not status:
        return None, "the board would not say which column work is picked up from"
    def read() -> list[tuple[str, list[str]]]:
        if (list(getattr(project, "pickup_priority", None) or [])
                or list(getattr(project, "pickup_requires_any", None) or [])):
            return [(str(r), list(labels)) for r, labels in items_with_labels(board, status)]
        return [(str(r), []) for r in board.items_in_status(status)]

    column = read()
    if not column:
        # AN EMPTY ANSWER IS ASKED ABOUT: that read answers `[]` for a board it could not read (it
        # is the poller's hottest, and one bad read must not stop a tick), and a queue said empty
        # over a failed read is a person told that nothing is authorised
        placed = board.columns()
        if placed is None:
            raise RuntimeError(f"the board answered no card for {status!r} and could not say that "
                               "there is none")
        if status in placed.values():
            # READ AGAIN BEFORE IT IS CALLED A FAILURE: a card can be queued between the two reads
            # (cards of one breakdown are queued side by side), and that refused the second one
            column = read()
            if not column:
                raise RuntimeError(f"the board answered no card for {status!r} and could not say "
                                   "that there is none")
    return column, ""


def _from_the_board(project, tickets):
    """A reader of the cards out of the board read itself — each card's body parsed as the tracker
    parses it (`parse_ticket_body`) — for a caller that must not spend a read per queued card."""
    from beeverforge.adapters.forge.registry import repo_of
    from beeverforge.adapters.tracker.parse import parse_ticket_body

    by_ref = {str(t.number): t for t in tickets}
    repo = repo_of(project) or ""

    def read(ref: str):
        found = by_ref.get(str(ref))
        if found is None:
            raise LookupError(f"#{ref} is not in the board read")
        card = parse_ticket_body(id=str(found.number), title=found.title or "",
                                 body=found.body or "", repo=repo)
        return card.model_copy(update={
            "state": found.state or "open",
            # …AND THE REPOSITORY ITS BOARD KEEPS BESIDE IT, which its text need not say (#1288)
            "belongs_to": getattr(found, "repo", "") or card.belongs_to})

    return read


def queue(project, *, tracker=None, from_the_board: bool = False,
          read_first: bool = False) -> Queue:
    """The project's TO-DO queue, read ONCE, in the order its cards will start — the ONE answer the
    board read's `position`, the Tech Lead's `queue.md`, the product owner role's board and the asks
    to queue and to reorder give (T6). NEVER RAISES: what could not be read is `why`.

    THE ORDER WAS THE TRACKER'S, NOT THE PICKUP'S. The refs came from the board read, which lists
    the most recently updated card first: a queue confirmed as #145, #146, #67, #89, #129 — ranked
    in that order on the board, and started from #145 — was read #129 … #145, so the board said
    "Next to start" on the card that would start last, and an ask to put a card "before" another
    wrote the inverted order back onto the board. The order is now read as the pickup reads it.

    `from_the_board` reads each queued card out of the board read (the product owner role's facts,
    built per message) instead of asking the tracker for each one. `read_first` reads them out of it
    too, and asks the tracker only for a card the board read does not hold: the board page's read,
    where a question per card was most of its time (#948)."""
    from beeverforge.credentials import deployment_tracker_token, tracker_token_for
    from beeverforge.product.board import read_board, stages_for
    from beeverforge.product.queue import readiness as board_readiness
    from beeverforge.runtime.pickup_order import (
        lacking_a_label,
        places,
        start_order,
        undelivered_of,
    )
    from beeverforge.runtime.predecessors import closed_and_still_to_come

    try:
        token = tracker_token_for(project) or deployment_tracker_token(project) or None
        # THE WHOLE BOARD, as the board read takes it (`limit=0`): a card the queue waits for that
        # was last touched months ago is still open, and a window of the 300 newest cards would
        # not see it — and number a card the pickup holds
        tickets, error = read_board(project, token=token, limit=0)
        if error:
            return Queue(None, {}, str(error)[:200])
        todo = [str(n) for n in board_readiness(
            tickets, stages=stages_for(project, tickets, token=token)).todo]
        column, unranked = _pickup_column(project, token)
    except Exception as exc:  # noqa: BLE001 -- said as a gap, never as an empty queue
        log.warning("could not read the TO-DO queue of %s (%s)", getattr(project, "name", "?"),
                    str(exc)[:160])
        return Queue(None, {}, f"the board could not be read ({str(exc)[:120]})")
    # WHICH CARDS THE PICKUP HOLDS BACK FOR A LABEL, read from the labels its own column read
    # answers — not known without that read, and then nothing is said held
    labelled = column is not None
    if column is None:
        log.info("BEEVERFORGE_QUEUE_BOARD_ORDER %s: %s", getattr(project, "name", "?"), unranked)
        column = [(ref, []) for ref in todo]
    if from_the_board:
        get_ticket = _from_the_board(project, tickets)
    else:
        if tracker is None:
            from beeverforge.techlead.conversation import tracker_for

            try:
                tracker = tracker_for(project)
            except Exception as exc:  # noqa: BLE001 -- said as a gap, never as an empty queue
                log.warning("could not reach the tracker of %s for its queue (%s)",
                            getattr(project, "name", "?"), str(exc)[:160])
                return Queue(None, {}, f"the tracker could not be reached ({str(exc)[:120]})")
        if tracker is None:
            return Queue(None, {}, "the tracker could not be reached")
        get_ticket = tracker.get_ticket
    in_the_read = _from_the_board(project, tickets)
    on_the_board = {str(t.number) for t in tickets}
    read, unread, answered = {}, [], {}
    for at, (ref, _labels) in enumerate(column):
        try:
            ticket = (get_ticket if ref not in on_the_board
                      or (at < QUEUE_CAP and not read_first) else in_the_read)(ref)
            answered[ref] = str(getattr(ticket, "id", "") or "")
            # UNDER THE REFERENCE THE QUEUE HOLDS IT BY: on a board of two repositories a tracker
            # may answer `acme/web#4` as `#4`, which is the default repository's card
            if "/" in str(ref) and "/" not in str(ticket.id):
                ticket = ticket.model_copy(update={"id": str(ref)})
        except Exception as exc:  # noqa: BLE001
            unread.append(str(ref))
            log.info("BEEVERFORGE_QUEUE_CARD_UNREAD %s (%s) — listed by its reference, its place "
                     "not known", ref, str(exc)[:120])
            continue
        # A CLOSED CARD LEFT IN THE COLUMN IS NOT QUEUED: the pickup skips it (`_open_refs`)
        if str(getattr(ticket, "state", None) or "open").lower() == "open":
            read[ref] = ticket
    missed = len(unread)
    if missed and not read:
        return Queue(None, {}, f"none of the {missed} queued cards could be read "
                               f"({', '.join(_shown(r) for r in unread)})",
                     unread=tuple(unread))
    column = [(ref, labels) for ref, labels in column if ref in read]
    order = start_order(column, list(getattr(project, "pickup_priority", None) or []), read)
    # WHAT IS STILL OPEN ELSEWHERE ON THE BOARD holds a card that waits for it, as the pickup holds
    # it: being built, in review, parked, in the backlog — any card not closed
    queued = {ref for ref, _ in column}
    open_elsewhere = [t.number for t in tickets
                      if str(t.state or "open").lower() == "open" and str(t.number) not in queued]
    # …and a card the forge closed at its merge, whose watched deploy is still to come
    open_elsewhere += closed_and_still_to_come(project, tickets, read.values())
    why = (f"{missed} queued card(s) could not be read: "
           f"{', '.join(_shown(r) for r in unread)}") if missed else ""
    bare: dict[str, list[str]] = {}
    for ref in order:
        # by the id the tracker answered, which a reader holding the card itself asks by
        bare.setdefault(answered.get(ref, "").strip().lstrip("#"), []).append(ref)
    alias = {number: refs[0] for number, refs in bare.items()
             if number and len(refs) == 1 and refs[0] != number}
    required = list(getattr(project, "pickup_requires_any", None) or []) if labelled else []
    # A CARD A START DOOR WILL TURN AWAY AS IT IS has no number (`runtime/startable.py`): the one
    # reading of whether a card can start, from the card's record — "No. 1 starts next" was said
    # of a card the pickup would send back to the backlog
    turned = _turned_away(project, read)
    return Queue([read[ref] for ref in order],
                 places(order, read, open_elsewhere=open_elsewhere,
                        undelivered=undelivered_of(tickets),
                        needs_label=lacking_a_label(column, required), turned_away=turned), why,
                 column=tuple(ref for ref, _ in column), unread=tuple(unread), alias=alias)


def _turned_away(project, read: dict) -> dict[str, str]:
    """`{ref as the column spells it: why}` for each queued card a start door turns away as it is
    (`startable.turned_away`) — `{}` when it could not be read (said in the log)."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.runtime import startable

    try:
        found = startable.turned_away(project, read)
    except Exception as exc:  # noqa: BLE001 -- the queue is numbered as before, and the log says
        log.warning("BEEVERFORGE_QUEUE_TURNED_AWAY_UNREAD %s (%s)", getattr(project, "name", "?"),
                    str(exc)[:160])
        return {}
    return {ref: found[canonical_ref(ref)] for ref in read if canonical_ref(ref) in found}


def still_waits(project, tickets, refs, *, decided: dict[str, list[str]] | None = None
                ) -> dict[str, tuple[list[str], list[str]]]:
    """`{ref: (the cards it still waits for, the waits written on it that nobody could read)}` for
    each of `refs` out of one board read, judged as the queue judges its own cards
    (`pickup_order.places`) — so a card said to be free to start before it is queued is one the
    queue numbers after. A card the read does not hold is left out: nothing is known of it.
    `decided` is what some of them will wait for once a decision not written yet is."""
    from beeverforge.runtime.pickup_order import places
    from beeverforge.runtime.waits import unread_of

    read = _from_the_board(project, tickets)
    still_open = [str(t.number) for t in tickets if str(t.state or "open").lower() == "open"]
    out = {}
    for ref in refs:
        try:
            card = read(ref)
        except Exception as exc:  # noqa: BLE001 — said by the caller as not known
            log.info("BEEVERFORGE_QUEUE_CARD_UNREAD %s (%s) — what it waits for is not known", ref,
                     str(exc)[:120])
            continue
        if str(ref) in (decided or {}):
            card = card.model_copy(update={"depends_on": list(decided[str(ref)])})
        place = places([str(ref)], {str(ref): card},
                       open_elsewhere=[r for r in still_open if r != str(ref)])[str(ref)]
        out[str(ref)] = (list(place.held_by), list(unread_of(card)))
    return out


def in_the_order_they_start(found: Queue, refs: list[str]) -> list[str]:
    """`refs` — cards just queued — IN THE ORDER THEY WILL START, read from `found` (`queue`): the
    cards with a number first, in the order that numbers them, then the ones with none — that wait
    (`held_by`) for another card, or that the pickup holds back for lacking a required label
    (`needs_label`) — which start later whatever their line in the column. "The factory starts
    with the first" is then true of the first one named. A card the queue does not hold keeps its
    place after the others."""
    from beeverforge.contracts.refs import canonical_ref

    if not found.cards:
        return list(refs)
    order = [canonical_ref(c.id) for c in found.cards]
    named = [r for r in order if r in refs]
    started = [r for r in named if getattr(found.place(r), "position", None) is not None]
    waiting = [r for r in named if r not in started]
    return started + waiting + [r for r in refs if r not in order]


def todo_cards(project, *, tracker=None) -> tuple[list | None, str]:
    """`(the cards in TO-DO as contract Tickets IN THE ORDER THEY WILL START, "")`, or
    `(None, why)` when the board or a card could not be read — `queue`'s answer, for a caller that
    needs only the cards."""
    found = queue(project, tracker=tracker)
    return found.cards, found.why


def _waits(card) -> list[str]:
    from beeverforge.runtime.waits import waits_of

    return waits_of(card)


def _unread(card) -> list[str]:
    from beeverforge.runtime.waits import unread_of

    return unread_of(card)


def _shown(ref) -> str:
    """A card as a person writes it: `#146`, `acme/web#4`, and a Jira key bare (`DAR-7`)."""
    from beeverforge.contracts.refs import ref_label

    return ref_label(ref)


def render_queue(cards, verdicts: dict[str, str], *, why: str = "",
                 verdict_asked: bool = True, places: dict | None = None,
                 unread=(), judged: set[str] | None = None) -> str:
    """The TO-DO queue, IN THE ORDER ITS CARDS WILL START (`queue`), each card with its number in
    that order — or what it waits for instead — and its start verdict; or the gap that says the
    queue could not be read (never an empty queue). `places` is `queue`'s; without it a card is
    numbered by its line.

    `judged` (from `queue_not_ready`) names the cards the check reached a verdict on. A card
    outside it is "not checked", never "ready to start": its check raised, or it was cleared
    without the project's checks because the manifest could not be read. This said "ready to
    start" of every card not in `verdicts`, which holds only the cards the check blocks. None:
    every card counts as judged, for a caller that has no check to ask."""
    from beeverforge.runtime.circles import shown
    from beeverforge.runtime.pickup_order import said_needs_label

    if cards is None:
        return ("# The TO-DO queue\n\nThe queue could not be read"
                + (f": {why}" if why else "") + ". This is NOT an empty queue.\n")
    lines = ["# The TO-DO queue", "",
             "In the order the cards will start: No. 1 starts next. A card that waits for another "
             "has no number until that card is delivered, and a card the factory does not pick up "
             "for lacking a required label has none until a person labels it. Say this order, "
             "these numbers.", ""]
    if not verdict_asked:
        lines += ["(The start check is not available on this deployment, so no card below is "
                  "known to be ready or not.)", ""]
    if not cards and not unread:
        lines.append("Nothing is queued.")
    for line, card in enumerate(cards, start=1):
        ref = str(card.id).lstrip("#")
        said = verdicts.get(ref)
        verdict = (f"WILL STOP AT ITS START -- {said}" if said
                   else "readiness not checked" if not verdict_asked
                   else "ready to start" if judged is None or ref in judged
                   else "readiness not checked: the start check could not be completed for it")
        place = (places or {}).get(ref)
        held = list(getattr(place, "held_by", ()) or ())
        # A LINE NUMBER ONLY WHEN NO PLACES WERE GIVEN: with them, a card they hold no place for
        # has none known — never the line it is printed on, which would give two cards one number
        number = getattr(place, "position", line) if place is not None else (
            line if places is None else None)
        lacks = tuple(getattr(place, "needs_label", ()) or ())
        circle = tuple(getattr(place, "circle", ()) or ())
        turned = str(getattr(place, "turned_away", "") or "")
        if circle:
            verdict = "it cannot start until a person corrects one of those waits"
        elif turned:
            verdict = f"a start door turns it back to the backlog -- {turned}"
        head = (f"in a circle of waits, or behind one ({shown(circle)}), so it has no number"
                if circle else
                "it has no number" if turned else
                f"waits for {', '.join(_shown(w) for w in held)} (no number until then)" if held
                else f"no number: it {said_needs_label(lacks)}" if lacks
                else f"No. {number}" if number is not None
                else "its place in the queue is not known")
        waits = [w for w in _waits(card) if w not in held]
        tail = ("" if not waits else f"; waits for {', '.join(_shown(w) for w in waits)}"
                if places is None else
                f"; decided to wait for {', '.join(_shown(w) for w in waits)}, no longer open")
        # A WAIT NOBODY COULD READ IS NOT A CARD READY TO START: which card it means is settled when
        # its turn comes, and it then waits for that one
        words = _unread(card)
        if words:
            tail += ("; a wait written on it names no card and could not be read ("
                     + "; ".join(f"“{e}”" for e in words)
                     + "), and which card it means is settled before it starts")
        lines.append(f"- {_shown(ref)} {getattr(card, 'title', '')}: {head}; {verdict}{tail}")
    lines += _unread_lines(unread, "its place in the queue, whether it can start and what it "
                                   "waits for are not known")
    if why:
        lines += ["", f"Note: {why}."]
    return "\n".join(lines) + "\n"


#: WHAT THE TECH LEAD KNOWS ABOUT A WAIT, said above every list of them (#1025): a wait is a
#: decision with a cause, and the door that changes it is a person's — never the factory's owner.
_WAITS_ARE_DECISIONS = (
    "A card waits only for the cards its decision names (`depends_on` on the card) -- never for a "
    "card its text merely mentions. Each wait below says who decided it, when and from which "
    "sentence. When somebody says a wait is wrong (\"this card does not wait for that one\"), "
    "tell them how to change it: a product admin says it to the product owner, which records it "
    "with `product_correct_split` (`depends_on=none` for no card, or the list of cards), on any "
    "card not started. Never send them to the factory's owner or an operator for this.")


def _unread_lines(unread, what: str) -> list[str]:
    """A line per queued card that could not be read — listed by its reference, never left out
    (the call of 2026-12-12) — saying what is not known about it."""
    return [f"- {_shown(ref)}: could not be read just now — {what}. This is NOT a card that is "
            "not queued." for ref in unread or ()]


def render_edges(cards, *, unread=()) -> str:
    """What waits for what — each card's decision (`depends_on`), with who decided it, when, from
    which sentence and how to change it (#1025); a card its text only names is no wait."""
    from beeverforge.runtime import circles
    from beeverforge.runtime.waits import cause

    if cards is None:
        return ("# What waits for what\n\nThe queue could not be read, so what waits for what is "
                "not known. This is NOT 'nothing waits'.\n")
    lines = ["# What waits for what", "", _WAITS_ARE_DECISIONS, ""]
    graph = {circles.key(c.id): [circles.key(w) for w in _waits(c)] for c in cards}
    for found in circles.every(graph):
        lines += [f"CIRCLE OF WAITS: {circles.shown(found)}. Each of these waits for the next, so "
                  "none can be delivered first, and none of them, nor a card that waits on one, is "
                  "started. Say so, and propose which wait is wrong, with the reason you read on "
                  "the cards below. Only a product admin's yes to the product owner changes it.",
                  ""]
    edges = 0
    for card in cards:
        waits, words = _waits(card), _unread(card)
        if not waits and not words:
            continue
        edges += 1
        ref = _shown(str(card.id).lstrip("#"))
        why = getattr(card, "waits_decided", None)
        if not waits:
            lines.append(f"- {ref} waits for a card that could not be read. "
                         + cause(why, card=ref, waits_for=waits, language="en", unread=words))
            continue
        lines.append(f"- {ref} waits for {', '.join(_shown(w) for w in waits)} and starts by "
                     "itself once " + ("they are" if len(waits) > 1 else "it is") + " delivered. "
                     + cause(why, card=ref, waits_for=waits, language="en", unread=words))
    if not edges:
        lines.append("No queued card that could be read waits for another." if unread
                     else "No queued card waits for another.")
    lines += _unread_lines(unread, "what it waits for is not known")
    return "\n".join(lines) + "\n"


def render_holds(parked: list[dict], *, why: str = "",
                 lane: dict | None = None, awaiting: dict[str, str] | None = None) -> str:
    """What each stop holds behind it — nothing of the lane (ADR-0065), only the cards that
    `depends_on` it — beside the PROJECT'S LANE (`lanes.told_lines`): how many cards it builds at a
    time, which work now, which take the next places and what waits behind them; the floor only as
    the deployment's ceiling (#1031). And the cards awaiting refinement with the product owner,
    which hold no lane (`runtime/endings.py`)."""
    from beeverforge.runtime import lanes

    lines = ["# What each stop holds behind it", ""]
    if lane is not None:
        lines += ["## The project's lane", "", *lanes.told_lines(lane), ""]
    else:
        lines += ["(The project's lane could not be read: never count the floor's slots as room "
                  "for this project's cards.)", ""]
    if not parked:
        lines.append("Nothing is stopped, so nothing is held.")
    for job in parked:
        lines.append(f"- {_shown(job.get('issue', '?'))} {job.get('title', '')} is stopped, "
                     f"waiting on {job.get('waiting') or 'a person'}; it holds no place in the "
                     f"project's lane, and only a card that depends on it waits for it")
    if awaiting:
        lines += ["", "## Awaiting refinement with the product owner", "",
                  "In the backlog because a run found they need refining: they hold no lane, and "
                  "none starts until it is corrected or a person says on it what the next run "
                  "should do. The product owner takes each to its requester.", ""]
        lines += [f"- {_shown(ref)}: {said}" for ref, said in awaiting.items()]
    elif awaiting is None:
        lines += ["", "(Which cards await refinement could not be read -- this is NOT 'none'.)"]
    if why:
        lines += ["", f"Note: {why}."]
    return "\n".join(lines) + "\n"


def lane_of(project, jobs: list[dict]) -> dict | None:
    """The project's lane as the roles are told it (`lanes.told`), from this project's `jobs` —
    None, said in the log, when it cannot be said."""
    try:
        from beeverforge.runtime import lanes
        from beeverforge.runtime.temporal import max_concurrent_jobs

        name = str(getattr(project, "name", "") or "")
        return lanes.told(name, lanes.lane_of(project), jobs, lanes.recorded(name),
                          slots=max_concurrent_jobs(), every_project=False)
    except Exception as exc:  # noqa: BLE001 -- the lane is one section of the file
        log.warning("could not say the lane of %s (%s)", getattr(project, "name", "?"),
                    str(exc)[:160])
        return None


def awaiting_refinement(project) -> dict[str, str] | None:
    """The cards awaiting refinement with the product owner (`runtime/endings.py`), by ref -- `{}`
    on a deployment that keeps no record, None when the record could not be read."""
    from beeverforge.runtime import endings

    try:
        found = endings.awaiting_in(project)
    except endings.Unreadable as exc:
        log.warning("could not read the cards' record of %s (%s)", getattr(project, "name", "?"),
                    exc)
        return None
    return {ref: endings.said_awaiting(ending, language="en") for ref, ending in found.items()}


# -- the product's record -----------------------------------------------------------------------

_NOT_READ = ("the product's record (requirements, decisions, documents) could not be read -- this "
             "is NOT 'the product recorded nothing'")


def _product_context(project):
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.product.loader import load_product_context

    token = forge_token_for(project) or deployment_forge_token(project) or None
    return load_product_context(project, token=token)


def product_record_for(project) -> tuple[Path | None, list[str]]:
    """`(a temp directory holding the product's record, gaps)`, mounted like the knowledge bundle.

    A product that is off, or a project with none, is `(None, [])`: nothing was attempted, so
    nothing failed. A read that failed is `(None, [a gap that says it is not an absence])`.
    The caller discards the directory with `discard_record`."""
    try:
        ctx = _product_context(project)
        if not getattr(ctx, "available", False) or not getattr(ctx, "docs_path", ""):
            return None, []
        base = Path(ctx.docs_path)
        wanted = [str(getattr(ctx, "requirements_dir", "") or "requirements").strip("/"),
                  *_RECORD_DIRS]
        into = Path(tempfile.mkdtemp(prefix="beeverforge-record-"))
        copied = 0
        for name in dict.fromkeys(wanted):
            src = base / name
            if src.is_dir():
                shutil.copytree(src, into / name, dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns(".git"))
                copied += 1
        if not copied:
            shutil.rmtree(into, ignore_errors=True)
            return None, []
        return into, []
    except Exception as exc:  # noqa: BLE001 -- a missing record costs the record, never the answer
        log.warning("could not mount the product's record for %s (%s)",
                    getattr(project, "name", "?"), str(exc)[:160])
        return None, [_NOT_READ]


def discard_record(path: Path | None) -> None:
    if path is not None and Path(path).name.startswith("beeverforge-record-"):
        shutil.rmtree(path, ignore_errors=True)
