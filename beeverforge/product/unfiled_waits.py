"""The cards that wait on a part of their requirement that had no card when they were filed, and
how such a wait becomes the card it is for.

SEEN ON A DEPLOYMENT: 48 open cards waited on 8 titles no card carried. A breakdown files a front
that builds on a refused one waiting on its TITLE (`contracts/waiting.py`, #487) — there is no
number yet — and nothing ever wrote the number: the part was filed by the next round or a later
breakdown, often under a shorter title, and the cards behind it waited for the old one for ever.

ONE WAY A TITLE BECOMES A CARD (`settle`), for a breakdown that files the missing part
(`ProductModule.file_issues`) and for the cards already on a board (`beeverforge waits repair`):
the number is written in the card's `depends_on` through the card's own door, with one comment, and
the section naming the title goes. ONLY A VERIFIED MATCH IS WRITTEN: a card that carries the title
whole, the front the breakdown itself said completes it, or the card an operator named. What has no
match, or could be more than one card, stays a wait nobody could place, and every reader says so.

A PART BELONGS TO THE REQUIREMENT ITS TITLE NAMES (`owner`), and to the requirement of the cards
that wait on it when it names none: four cards of one requirement waited on a title that began with
another one's number, and the breakdown that filed it looked only at its own cards.

A REQUIREMENT THAT WAS REPLACED HANDS ITS PARTS TO WHAT REPLACED IT: a title that names a
superseded requirement is a part of the one in force at the end of its chain (`known_to(...)
.carrier`), where the part was filed again, and a card of that requirement that carries the same
words under its own number (`REQ-0013: …` for `REQ-0012: …`) is the part. THE PLATFORM SETTLES THE
ONE THAT IS UNAMBIGUOUS (`settle_by_the_platform`, on the hourly round): when exactly one card, open
or delivered, carries the part, the wait is written as that card through the same door the repair
uses, and the card says who settled it and why. Several, or none, is a person's, asked with the
cards it could be.

NOTHING IS OVERWRITTEN: the card is read again right before it is written, and one whose wait a
person decided, or that was settled meanwhile, is left as it is — so running twice writes once.

THE SENTENCE OUTLIVES THE WAIT (`amend`). A card of a breakdown that built on a part not filed yet
says so in its body ("a part … that is not filed yet. Do not start it before that one is."), and
only a card that is waiting was ever settled: three cards, closed and delivered for days, kept
saying a part they were built on was not filed. EVERY CARD WHOSE BODY CARRIES THE SENTENCE, open or
closed, is brought up to date when its part has a card (the one that carries its title, or the one
a breakdown's outcome says covers it) — the sentence names the card — and when the requirement it
belongs to is out of force, when the sentence is taken out: nothing is waited for. It is written
through the tracker's own write, recorded on the card as the platform's (`CardEvent.AMENDED`, which
moves nothing: a closed card stays closed), once, and at most `AMENDED_PER_ROUND` cards a round.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from functools import partial

from beeverforge.contracts.refs import canonical_ref, ref_label, ref_sort_key
from beeverforge.contracts.waiting import as_titled, title_in, whole_title_in
from beeverforge.product import card_text

log = logging.getLogger("beeverforge.product.unfiled_waits")

#: The classes of the lines: a wait written as the card it is, and one that could not be.
SETTLED = "BEEVERFORGE_UNFILED_WAIT_SETTLED"
NOT_SETTLED = "BEEVERFORGE_UNFILED_WAIT_NOT_SETTLED"
#: The lines for a sentence about a part "not filed yet" brought up to date, and for one not.
AMENDED_LINE = "BEEVERFORGE_UNFILED_SENTENCE_AMENDED"
NOT_AMENDED = "BEEVERFORGE_UNFILED_SENTENCE_NOT_AMENDED"
#: How many cards one round brings up to date: a board with hundreds of them is corrected over
#: several rounds, never in one.
AMENDED_PER_ROUND = 25
#: Who made the change, as a card's record names it.
BY_THE_PLATFORM = "the platform"

#: The requirement at the HEAD of a title: `REQ-0005: …`, `REQ-5 …`. One named further on is
#: mentioned, and owns nothing.
_NAMED_FIRST = re.compile(r"\s*REQ[- ]?#?(\d{1,6})\b", re.IGNORECASE)


@dataclass(frozen=True)
class Part:
    """One part of a requirement that cards wait on by its title: the cards, as the board names
    them, whichever requirement they execute, the requirement the part is of (`owner`), and the
    cards of that requirement that carry the title."""

    title: str
    waiting: tuple[str, ...] = ()
    requirement: int | None = None
    matches: tuple[str, ...] = ()
    #: the cards of the same requirement it could be under another title, for a person to say
    candidates: tuple[tuple[str, str], ...] = field(default=())


def _parsed(ticket):
    from beeverforge.adapters.tracker.parse import parse_ticket_body

    return parse_ticket_body(id=ref_label(ticket.number), title=ticket.title or "",
                             body=ticket.body or "", repo="")


def title_awaited(ticket) -> str:
    """The title of the part `ticket` still waits on — `""` for a card that waits on none, or whose
    wait a person decided. A card that cannot be read waits on the title its body shows: not read
    is not "waits for nothing"."""
    title = title_in(getattr(ticket, "body", "") or "")
    if not title:
        return ""
    try:
        return title if title in _parsed(ticket).waits_unread else ""
    except Exception as exc:  # noqa: BLE001 — said, and the wait stands
        log.warning("%s card=%s — it could not be read (%s); the title it names still holds it",
                    NOT_SETTLED, ref_label(ticket.number), str(exc)[:160])
        return title


class _Known:
    """Whether the product has a requirement of a number, in force or proposed (`__call__`), and
    which requirement in force carries one that was replaced (`carrier`)."""

    def __init__(self, corpus) -> None:
        self._corpus = corpus

    def __call__(self, number: int) -> bool:
        return bool(getattr(self._corpus.by_number(number), "is_live", False))

    def holds(self, number: int) -> bool:
        """Whether the corpus has a requirement of this number at all, in force or not. One it has
        not is not "out of force": the corpus read may be older than the requirement."""
        return self._corpus.by_number(number) is not None

    def carrier(self, number: int) -> int | None:
        """The requirement at the end of the chain of replacements of `number`, when that one is in
        force; None for one in force itself, one dropped, or a chain that ends in a text that is
        not (what carries the need is then nobody)."""
        from beeverforge.product.unfiled import retirement

        found = retirement(self._corpus, number)
        return None if found is None else found.carrier


def known_to(corpus) -> Callable[[int], bool] | None:
    """Whether the product has a requirement of this number, in force or proposed — None when the
    corpus cannot be asked, which is never "it has none". What it returns also says which
    requirement carries one that was replaced (`_Known.carrier`)."""
    return _Known(corpus) if callable(getattr(corpus, "by_number", None)) else None


def named_in(title: str, known: Callable[[int], bool] | None = None) -> int | None:
    """The requirement `title` says it is a part of, at its head — None when it names none, or one
    that `known` says the product does not have."""
    found = _NAMED_FIRST.match(title or "")
    number = int(found.group(1)) if found else None
    return None if number is None or (known is not None and not known(number)) else number


def owner(title: str, waiting: int | None,
          known: Callable[[int], bool] | None = None) -> int | None:
    """The requirement the part `title` is of: the one its title names, or `waiting`, the
    requirement of the card that waits on it."""
    named = named_in(title, known)
    if named is not None:
        return named
    # A REQUIREMENT THAT WAS REPLACED: its part is the one in force that carries its need
    head = _NAMED_FIRST.match(title or "")
    carrier = getattr(known, "carrier", None)
    carried = carrier(int(head.group(1))) if head and callable(carrier) else None
    return waiting if carried is None else carried


def parts_awaited(tickets, *, known: Callable[[int], bool] | None = None) -> list[Part]:
    """Every part the open cards of `tickets` wait on by its title, in board order, with the cards
    of the part's requirement (`owner`) that carry that title and the ones it could be. `known`
    says which requirements the product has (`known_to`); left out, a number a title names is taken
    as one it has. Pure."""
    from beeverforge.lifecycle.ports import withdrawn
    from beeverforge.product.module import _cited_requirement, _executing

    waiting: dict[tuple[str, int | None], list] = {}
    for t in sorted(tickets or (), key=lambda t: ref_sort_key(t.number)):
        title = title_awaited(t) if t.state != "closed" else ""
        if title:
            of = owner(title, _cited_requirement(t.body or ""), known)
            waiting.setdefault((as_titled(title), of), []).append((title, t))
    out = []
    for (key, number), found in waiting.items():
        behind = {t.number for _title, t in found}
        # A PART IS A PART OF ITS REQUIREMENT: a card of another one that carries the same title is
        # another card, and one closed without delivery delivered nothing
        of_it = [t for t in (_executing(tickets, number) if number is not None else tickets or ())
                 if t.number not in behind and not withdrawn(t)]
        out.append(Part(title=found[0][0], requirement=number,
                        waiting=tuple(ref_label(t.number) for _title, t in found),
                        matches=tuple(ref_label(t.number) for t in of_it
                                      if _carries(t, key, found[0][0])),
                        candidates=tuple((ref_label(t.number), str(t.title or "").strip())
                                         for t in of_it) if number is not None else ()))
    return out


#: What a card's title opens with when it says whose part it is: `REQ-0012: `, `REQ-5 AC 2 — `.
_OF_REQUIREMENT = re.compile(r"^\s*REQ[- ]?#?\d{1,6}\s*(?:AC\s*\d+\s*)?[:—–-]\s*", re.IGNORECASE)


def _plain(title: object) -> str:
    """A title as it is compared across requirements: without the number it opens with."""
    return as_titled(_OF_REQUIREMENT.sub("", " ".join(str(title or "").split())))


def _carries(ticket, key: str, title: str) -> bool:
    """Whether `ticket` carries the part `title` (`key`, as `as_titled` spells it): its own title,
    or the same words under the number of the requirement that carries the part now."""
    # A CARD FILED UNDER A SHORTENED TITLE carries the whole one at the top of its body
    names = [ticket.title, whole_title_in(getattr(ticket, "body", "") or "")]
    return any(as_titled(n) == key or (bool(_plain(title)) and _plain(n) == _plain(title))
               for n in names if n)


def settle(project, tickets, named: Mapping[str, Iterable[str]], *, tracker, board=None,
           default_repo: str = "", only: Iterable[str] | None = None,
           platform: bool = False) -> list[tuple[str, list[str]]]:
    """Write, on every open card of `tickets` that waits on a title `named` gives cards for, those
    cards instead — `(card, the cards)` for each one written. `named` is keyed as
    `waiting.as_titled` spells a title. A wait that would close a circle is not written, and neither
    is one whose card cannot be read again or whose door refuses: each is said in the log, and the
    card keeps the wait it had. `only` names the cards to look at (every one when left out):
    `tickets` is the whole board either way, which a circle is looked for in. `platform`: the wait
    is settled by the platform and not at anybody's word, and the comment on the card says so, and
    why. NEVER RAISES."""
    from beeverforge.runtime import circles

    out = []
    graph = None
    looked = None if only is None else {canonical_ref(r) for r in only}
    for t in tickets or ():
        if looked is not None and canonical_ref(t.number) not in looked:
            continue
        title = title_awaited(t) if t.state != "closed" else ""
        refs = [ref_label(r) for r in dict.fromkeys(
            canonical_ref(r) for r in named.get(as_titled(title), ()))] if title else []
        if not refs:
            continue
        if graph is None:
            graph = circles.of_the_board(tickets, default_repo=default_repo)
        try:
            why = _settle_one(project, t, title, refs, tickets, tracker=tracker, board=board,
                              default_repo=default_repo, graph=graph, platform=platform)
        except Exception as exc:  # noqa: BLE001 — one card never stops the others
            why = str(exc)[:160] or type(exc).__name__
        if why:
            log.warning("%s project=%s card=%s waits on “%s”, which is %s: not written (%s)",
                        NOT_SETTLED, getattr(project, "name", "?"), ref_label(t.number), title[:80],
                        ", ".join(refs), why)
            continue
        log.info("%s project=%s card=%s waits for %s, which is “%s”", SETTLED,
                 getattr(project, "name", "?"), ref_label(t.number), ", ".join(refs), title[:80])
        graph.setdefault(circles.key(t.number, default_repo), []).extend(
            circles.key(r, default_repo) for r in refs)
        out.append((ref_label(t.number), refs))
    return out


def _settle_one(project, t, title: str, refs: list[str], tickets, *, tracker, board,
                default_repo: str, graph, platform: bool = False) -> str:
    """`""` when the wait was written on the card `t`, else why it was not. Under the Tech Lead's
    name: the wait is its decision, and only the number of what it decided is new."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.contracts.ticket import TECH_LEAD
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.product.authoring import with_wait_settled
    from beeverforge.product.board import stages_for, stages_of
    from beeverforge.product.language import recorded
    from beeverforge.product.module import _a_wait_that_cannot_be, _now_utc
    from beeverforge.runtime import waits

    me = ref_label(t.number)
    bad = _a_wait_that_cannot_be(t.number, refs, tickets, default_repo=default_repo, graph=graph)
    if bad:
        return f"it cannot wait for {bad}"
    # READ AGAIN RIGHT BEFORE IT IS WRITTEN: the read that found it is minutes old, and a person may
    # have edited the card, or decided, meanwhile
    body = str(getattr(tracker.get_ticket(me), "raw", "") or "")
    card = parse_ticket_body(id=me, title=t.title or "", body=body, repo="")
    if title not in card.waits_unread:
        return "what it waits for was decided meanwhile"
    after = with_wait_settled(body, card, title, refs, by=TECH_LEAD, at=_now_utc())
    now = parse_ticket_body(id=me, title=t.title or "", body=after, repo="")
    closed = {canonical_ref(x.number) for x in tickets if x.state == "closed"}
    still = [r for r in refs if canonical_ref(r) not in closed]
    say = waits.said_delivered
    if still:
        # AS ITS OWN BOARD NAMES ITS COLUMNS: the hourly round hands no board here
        stages = stages_of([t], board) if board is not None else stages_for(project, [t])
        say = partial(waits.said_waits, queued=stages.get(t.column) != "backlog")
    note = say(still or refs, decision=now.waits_decided, card=me, language=recorded(project))
    if platform:
        note = f"{note} {waits.said_by_platform(refs, title=title, language=recorded(project))}"
    failed: list[str] = []

    def act():
        try:
            card_text.write(tracker, me, body, after)
        except Exception as exc:  # noqa: BLE001 — said by the caller; nothing was written
            failed.append(str(exc)[:160] or type(exc).__name__)
            return "unwritten"
        return None

    moved = transition(project, me, CardEvent.EDITED, by=TECH_LEAD, facts={"note": note}, act=act,
                       tracker=tracker, board=board,
                       columns={t.number: t.column} if t.column else {})
    return failed[0] if failed else str(moved.refused or "")


# ── the cards already on a board, repaired by one operator command ──────────────────────────────

@dataclass(frozen=True)
class Repair:
    """What `beeverforge waits repair` would write, or wrote: each part cards wait on by its title
    (`part`), the cards that are it (`refs`, none when nobody can say), how that is known (`how`:
    "title", "said", "" for not known), and why a card of it cannot be written (`refused`)."""

    part: Part
    refs: tuple[str, ...] = ()
    how: str = ""
    refused: tuple[tuple[str, str], ...] = ()
    written: tuple[str, ...] = ()


class NotRepaired(ValueError):
    """The repair cannot be planned as it was asked — said to whoever ran the command."""


def plan(tickets, said: Mapping[str, str] | None = None, *, default_repo: str = "",
         known: Callable[[int], bool] | None = None) -> list[Repair]:
    """What each wait on a title is, over the whole board `tickets`: the one card of the part's
    requirement (`owner`, with `known`) that carries the title, or the card an operator names for it
    (`said`, `{a card that waits: the card its part is}`). Several cards with the title, or none,
    is not known, and nothing is written. Raises `NotRepaired` for a card of `said` that waits on
    no title, or one the board does not hold open or delivered. Pure."""
    from beeverforge.lifecycle.ports import withdrawn
    from beeverforge.product.module import _a_wait_that_cannot_be
    from beeverforge.runtime import circles

    parts = parts_awaited(tickets, known=known)
    held = {canonical_ref(t.number).casefold(): t for t in tickets}
    named: dict[int, str] = {}
    for waits, is_card in (said or {}).items():
        at = next((i for i, p in enumerate(parts) if canonical_ref(waits).casefold()
                   in {canonical_ref(w).casefold() for w in p.waiting}), None)
        if at is None:
            raise NotRepaired(f"{ref_label(waits)} waits on no part by its title")
        found = held.get(canonical_ref(is_card).casefold())
        if found is None or withdrawn(found):
            raise NotRepaired(f"{ref_label(is_card)} is not on the board"
                              if found is None else
                              f"{ref_label(is_card)} was closed without being delivered")
        ref = ref_label(found.number)
        if named.setdefault(at, ref) != ref:
            raise NotRepaired(f"“{parts[at].title}” was said to be {named[at]} and {ref}")
    out = []
    graph = circles.of_the_board(tickets, default_repo=default_repo)
    for i, part in enumerate(parts):
        refs = (named[i],) if i in named else part.matches if len(part.matches) == 1 else ()
        refused = tuple((w, f"it cannot wait for {bad}") for w in part.waiting
                        if refs and (bad := _a_wait_that_cannot_be(
                            canonical_ref(w), list(refs), tickets, default_repo=default_repo,
                            graph=graph)))
        out.append(Repair(part, refs, "said" if i in named else "title" if refs else "", refused))
    return out


def repair(project, *, said: Mapping[str, str] | None = None, apply_it: bool = False,
           tracker=None, board=None, platform: bool = False) -> list[Repair]:
    """`plan` over `project`'s board, read whole; written only with `apply_it`, card by card through
    each card's door (`settle`). Raises `NotRepaired` when the board cannot be read: what was not
    read is not "no card waits"."""
    from dataclasses import replace

    from beeverforge.adapters.forge.registry import repo_of
    from beeverforge.product.board import read_board

    tickets, error = read_board(project, limit=0, fresh=True)
    if error:
        raise NotRepaired(f"the board could not be read: {error}")
    default = repo_of(project) or ""
    found = plan(tickets, said, default_repo=default, known=_requirements_of(project))
    if not apply_it:
        return found
    if tracker is None:
        from beeverforge.techlead.conversation import tracker_for

        tracker = tracker_for(project)
        if tracker is None:
            raise NotRepaired("the project's tracker could not be reached")
    out = []
    for one in found:
        wrote = settle(project, tickets, {as_titled(one.part.title): one.refs}, tracker=tracker,
                       board=board, default_repo=default, only=one.part.waiting,
                       platform=platform) if one.refs else []
        out.append(replace(one, written=tuple(ref for ref, _refs in wrote)))
    return out


# ── the sentence a card keeps after the part has its card ───────────────────────────────────────

@dataclass(frozen=True)
class Stale:
    """A card whose body says it builds on the part `title`, which is not filed yet, and what its
    sentence should say now: `refs`, the card that is the part, or none when nothing is waited for
    any more (`why`)."""

    card: str
    title: str
    refs: tuple[str, ...] = ()
    why: str = ""
    closed: bool = False


def stale(tickets, *, known: Callable[[int], bool] | None, covered: Mapping[tuple[int, str], str]
          | None = None, stages: Mapping[str, str] | None = None) -> list[Stale]:
    """Every card of `tickets`, open or closed, whose body carries the sentence of a part not filed
    yet (`contracts.waiting.section`) that is not true any more, and what to say instead.

    THE PART HAS A CARD when exactly one card of its requirement (`owner`) carries its title, or a
    breakdown's outcome says which covers it (`covered`, `(requirement, as_titled(title)) → card`).
    NOTHING IS WAITED FOR when the requirement the card or the part belongs to is out of force
    (`known` says it is not live). Anything else is still true and is left. An open card in the
    queue, whose wait in words `settle` writes as a card (one no person decided), is left to it:
    `stages` maps a column to the board's neutral key, and one that is unknown is left too. `known`
    None is a requirement nobody could read: nothing is changed. Pure."""
    from beeverforge.lifecycle.ports import withdrawn
    from beeverforge.product.module import _cited_requirement, _executing

    if known is None:
        return []
    out = []
    # A CARD CLOSED AS NOT DONE CARRIES NO PART (`ports.withdrawn`): a record of filed parts that
    # still names one is not the card the sentence says.
    given_up = {ref_label(c.number) for c in tickets or () if withdrawn(c)}
    for t in sorted(tickets or (), key=lambda t: ref_sort_key(t.number)):
        title = title_in(getattr(t, "body", "") or "")
        if not title:
            continue
        closed = t.state == "closed"
        queued = (stages or {}).get(getattr(t, "column", ""), "") in ("backlog", "todo", "")
        if queued and not closed and _to_be_settled(t):
            continue
        cited = _cited_requirement(t.body or "")
        number = owner(title, cited, known)
        head = _NAMED_FIRST.match(title)
        key = as_titled(title)
        refs = [r for n in (number, cited) if n is not None
                for r in [(covered or {}).get((n, key))] if r and r not in given_up]
        if not refs and number is not None:
            refs = [ref_label(c.number) for c in _executing(tickets, number)
                    if c.number != t.number and not withdrawn(c) and _carries(c, key, title)]
            refs = refs if len(refs) == 1 else []
        if refs:
            out.append(Stale(ref_label(t.number), title, tuple(dict.fromkeys(refs)), closed=closed))
            continue
        gone = [n for n in (number, cited, int(head.group(1)) if head else None)
                if n is not None and not known(n) and not _cannot_say(known, n)]
        if gone:
            out.append(Stale(ref_label(t.number), title, (), f"REQ-{gone[0]:04d} is out of force",
                             closed=closed))
    return out


_SAID_KEPT = 256
_NOT_IN_CORPUS: set[int] = set()


def _cannot_say(known, number: int) -> bool:
    """Whether the corpus `known` reads does not hold requirement `number` at all: that is not "out
    of force" (only a requirement the corpus records as not in force is), so the sentence is left,
    and said in the log once per number."""
    holds = getattr(known, "holds", None)
    if holds is None or holds(number):
        return False
    if number not in _NOT_IN_CORPUS:
        if len(_NOT_IN_CORPUS) >= _SAID_KEPT:
            _NOT_IN_CORPUS.clear()
        _NOT_IN_CORPUS.add(number)
        log.warning("%s requirement=REQ-%04d — the requirements read do not hold it (yet); the "
                    "sentences that name it are left as they are", NOT_AMENDED, number)
    return True


def _to_be_settled(ticket) -> bool:
    """Whether `settle` can still write the wait of this open card as a card: its wait in words is
    not decided by a person (`title_awaited`). A wait a person decided is left to nobody else, so
    its sentence is dead text that only the amend can bring up to date."""
    return bool(title_awaited(ticket))


def amend(project, found: Iterable[Stale], *, tracker, board=None,
          limit: int = AMENDED_PER_ROUND) -> list[Stale]:
    """Bring up to date, through the tracker's own write, the sentence of each card in `found` — at
    most `limit`, in the order given — and return the ones written. The card is read again right
    before: one whose sentence is gone or names another part is left. THE CHANGE IS THE PLATFORM'S
    AND IS RECORDED ON THE CARD WITH WHY (`CardEvent.AMENDED`): it moves nothing, so a closed card
    stays closed. NEVER RAISES: a card that cannot be written is said in the log and stands."""
    from beeverforge.contracts.waiting import settled, without
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.product.language import recorded
    from beeverforge.runtime import waits

    name, done = getattr(project, "name", "?"), []
    for one in list(found)[:max(0, limit)]:
        try:
            body = str(getattr(tracker.get_ticket(one.card), "raw", "") or "")
            if as_titled(title_in(body)) != as_titled(one.title):
                continue
            after = settled(body, one.refs) if one.refs else without(body)
            failed: list[str] = []

            def act(card=one.card, body=body, after=after, failed=failed):
                try:
                    card_text.write(tracker, card, body, after)
                except Exception as exc:  # noqa: BLE001 — said by the caller; nothing was written
                    failed.append(str(exc)[:160] or type(exc).__name__)
                    return "unwritten"
                return None

            said = waits.said_amended(one.title, list(one.refs), why=one.why,
                                      language=recorded(project))
            moved = transition(project, one.card, CardEvent.AMENDED, by=BY_THE_PLATFORM, why=said,
                               facts={"note": ""}, act=act, tracker=tracker, board=board)
            why = failed[0] if failed else str(getattr(moved, "refused", "") or "")
        except Exception as exc:  # noqa: BLE001 — one card never stops the others
            why = str(exc)[:160] or type(exc).__name__
        if why:
            log.warning("%s project=%s card=%s “%s”: not written (%s)", NOT_AMENDED, name,
                        one.card, one.title[:80], why)
            continue
        log.info("%s project=%s card=%s “%s” — %s", AMENDED_LINE, name, one.card, one.title[:80],
                 f"filed as {', '.join(one.refs)}" if one.refs else one.why)
        done.append(one)
    return done


def amend_by_the_platform(project, *, tickets=None, tracker=None, board=None,
                          known: Callable[[int], bool] | None = None) -> list[Stale]:
    """`stale` over the project's whole board, written (`amend`): the sentence of every card, open
    or closed, whose part has a card or whose requirement is out of force. A BOARD, A TRACKER OR A
    REQUIREMENT THAT CANNOT BE READ changes nothing, said in the log. Bounded per round
    (`AMENDED_PER_ROUND`) and once only: a card brought up to date no longer carries it. `known`
    is `known_to` of the requirements, for a caller that holds them (a breakdown); left out, they
    are read (`_requirements_of`)."""
    from beeverforge.product import board as product_board
    from beeverforge.product import unfiled

    name = getattr(project, "name", "?")
    if tickets is None:
        tickets, error = product_board.read_board(project, limit=0, fresh=True)
        if error:
            log.warning("%s project=%s — the board could not be read (%s): no sentence is "
                        "brought up to date", NOT_AMENDED, name, str(error)[:160])
            return []
    if not any(title_in(getattr(t, "body", "") or "") for t in tickets or ()):
        return []
    known = known or _requirements_of(project)
    if known is None:
        return []
    try:
        covered = {(n, key): o["ref"] for n, found in unfiled.outcomes(project).items()
                   for o in found if o.get("outcome") in (unfiled.FILED, unfiled.COVERED)
                   and o.get("ref")
                   for key in {as_titled(o["front"]), o.get("key") or as_titled(o["front"])}}
    except Exception as exc:  # noqa: BLE001 — the cards that carry the title are still read
        log.warning("%s project=%s — what became of the missing parts could not be read (%s)",
                    NOT_AMENDED, name, str(exc)[:160])
        covered = {}
    try:
        stages = product_board.stages_for(project, tickets)
    except Exception as exc:  # noqa: BLE001 — an open card is then left to `settle`
        log.warning("%s project=%s — the board's columns could not be read (%s): only closed "
                    "cards are brought up to date", NOT_AMENDED, name, str(exc)[:160])
        stages = {}
    found = stale(tickets, known=known, covered=covered, stages=stages)
    if not found:
        return []
    if tracker is None:
        from beeverforge.techlead.conversation import tracker_for

        tracker = tracker_for(project)
        if tracker is None:
            log.warning("%s project=%s — the tracker could not be reached", NOT_AMENDED, name)
            return []
    return amend(project, found, tracker=tracker, board=board)


def settle_by_the_platform(project) -> list[Repair]:
    """Every wait on the title of a part that exactly one card, open or delivered, carries (`plan`,
    which follows a replaced requirement to the one that carries its parts), written as that card
    by the platform (`repair`, with the comment that says so). What no card or several carry is
    left to a person, who is asked with the candidates. Returns what was found, `written` being the
    cards given the wait. RAISES `NotRepaired` when the board cannot be read. THEN the sentence of
    every card that says it builds on a part not filed yet is brought up to date (`amend`)."""
    found = repair(project, apply_it=True, platform=True)
    # THE SENTENCE A CARD KEEPS AFTER ITS PART HAS A CARD: said of every card, open or closed
    amend_by_the_platform(project)
    return found


def _requirements_of(project) -> Callable[[int], bool] | None:
    """`known_to` for the project's own requirements — None, said in the log, when they cannot be
    read: a number a title names is then taken as it is written."""
    try:
        from beeverforge.techlead.sight import _product_context

        ctx = _product_context(project)
        if ctx.available:
            return known_to(ctx.corpus)
        why = str(ctx.reason or "")
    except Exception as exc:  # noqa: BLE001 — the repair is of the board; this only places a title
        why = str(exc)
    log.warning("BEEVERFORGE_UNFILED_WAIT_REQUIREMENTS_UNREAD project=%s (%s) — a requirement a "
                "title names is taken as one the product has", getattr(project, "name", "?"),
                why[:160])
    return None


def repair_lines(found: list[Repair], *, applied: bool) -> list[str]:
    """The repair as the command prints it: every part, what it is or what it could be, and each
    card — written, to be written, or left as it was and why."""
    out: list[str] = []
    for one in found:
        of = f" (REQ-{one.part.requirement:04d})" if one.part.requirement is not None else ""
        out.append(f"“{one.part.title}”{of} — waited on by {', '.join(one.part.waiting)}")
        if not one.refs:
            if len(one.part.matches) > 1:
                out.append(f"  ? more than one card carries this title: "
                           f"{', '.join(one.part.matches)}. Say which it is with "
                           f"--is \"{one.part.waiting[0]}={one.part.matches[0]}\"")
                continue
            out.append("  ? no card carries this title; nothing is written for it")
            out += [f"    {ref} {title}" for ref, title in one.part.candidates]
            out.append(f"    If one of them is this part, say so with --is "
                       f"\"{one.part.waiting[0]}=<its number>\"; if none is, ask for the "
                       f"requirement's breakdown again: it files what has no card.")
            continue
        refused = dict(one.refused)
        how = "carries the title" if one.how == "title" else "as you said"
        out.append(f"  is {', '.join(one.refs)} ({how})")
        for ref in one.part.waiting:
            if ref in one.written:
                out.append(f"  ✓ {ref} now waits for {', '.join(one.refs)}")
            elif ref in refused:
                out.append(f"  ✗ {ref}: {refused[ref]}; it is left as it is")
            elif applied:
                out.append(f"  ✗ {ref} was not written; the log says why ({NOT_SETTLED})")
            else:
                out.append(f"  → {ref} would wait for {', '.join(one.refs)}")
    return out
