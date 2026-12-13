"""What the product owner asks the Tech Lead about the queue, and what it answers (flow v2 lot 5,
#1032).

THE PRODUCT OWNER HAS NO POWER TO PUT A CARD IN TO DO. The Tech Lead says what is ready. The person
may ASK that a card be queued, or moved up or down in the queue; the Tech Lead decides with ITS
authority — never the person's — and answers in place, in the project's language.

QUEUE: the start check runs (`sight.judge`, with the project's gates).
  - ready            -> the card moves to To do through the card's one door (`World.move_to_todo`),
                        and the answer is its place in the queue;
  - not ready        -> the plain reason, and nothing moves;
  - only a person can settle it (a criterion no check proves, material the builder cannot open, a
                        manual verification nobody accepted) -> the existing ask-first flow
                        (`asks.ask_first`): the PO looks in the record first, and what it cannot
                        settle becomes a needs-action conversation (`action_sessions`).
REORDER: refused when the card would go before one it waits for (or after one that waits for it);
otherwise the order is applied through the existing reorder mechanism (`World.reorder`).

EVERY REQUEST AND ITS ANSWER IS KEPT (ledger kind `TL_REQUEST`), bounded, and listed newest first
(`requests`). A request is OPENED when it arrives — an ask in flight, for as long as it is recent
(`IN_FLIGHT_MINUTES`) — and CLOSED when the answer is composed, so it is never a promise.

`World` is what the asks need of the factory; the live one is built by the catalogue
(`actions/catalog.py::_live_world`) and a test hands its own. NOTHING HERE RAISES: a world that
cannot be read is answered ("I could not read the board just now"), never silence.

NOTHING HERE BLOCKS THE EVENT LOOP: the rows run on the server's loop, and the world's reads — the
tracker, the board, the start check, the model round of the ask-first flow, the ledger — are
blocking calls. Each one goes through `asyncio.to_thread`, a worker thread, so no other request
waits on them.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta

log = logging.getLogger("beeverforge.product.techlead_asks")

#: What a list of requests carries, and how much of what the person said and the Tech Lead answered
#: is kept of each — the ledger is read through a window, and a request is a line, not an essay.
MAX_LISTED = 30
MAX_TEXT = 400
#: How long an open request still counts as an ask in flight. A process that died between the
#: opening and the closing must not leave a card "being asked about" for ever.
IN_FLIGHT_MINUTES = 10
#: How many questions one refused card puts to the person (the gather's own bound).
MAX_QUESTIONS = 2
QUEUE, REORDER = "queue", "reorder"
#: The kind of a start check that did not run: the readiness module is absent, or the check failed
#: for this card. It is not a verdict "ready" — the card is not queued (`unchecked`).
UNCHECKED = "unchecked"


def _person_kinds() -> frozenset[str]:
    from beeverforge.product import readiness as rd

    return frozenset({rd.NO_CHECK, rd.UNCITED_MATERIAL, rd.MANUAL_UNACCEPTED})


#: The readiness problems that only a person can settle: a criterion no check proves, material the
#: builder cannot open, a manual verification nobody accepted. Every other problem is the card
#: writer's to fix, and asking the person about it would be asking them to do the writer's work.
PERSON_KINDS = _person_kinds()


def stamp() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _bare(ref) -> str:
    return str(ref or "").strip().lstrip("#")


def _shown(ref) -> str:
    """A card as a person writes it, and as the order and the waits are compared here: `#146`,
    `acme/web#4`, `DAR-7`."""
    from beeverforge.contracts.refs import ref_label

    return ref_label(ref)


def _cut(text, limit: int = MAX_TEXT) -> str:
    return " ".join(str(text or "").split())[:limit]


def _say(key: str, language, **params) -> str:
    from beeverforge.techlead import voice

    return voice.say(voice.NARRATION, key, language, **params)


# ── the ledger: every request and its answer ───────────────────────────────────────────────────

def open_request(world, *, kind: str, card: str, by: str, text: str) -> str:
    """Record that a request arrived — an ask in flight — and return its id. A ledger that cannot
    be written is logged and the request goes on: the answer is the act, the record is its trace."""
    from beeverforge.memory.ledger import TL_REQUEST, open_loop

    ts = world.now()
    ident = hashlib.sha1(f"{ts}|{kind}|{card}|{by}".encode()).hexdigest()[:10]
    row = open_loop(TL_REQUEST, _cut(_bare(card), 40), owner="techlead", about=ident, ts=ts,
                    context={"kind": kind, "by": _cut(by, 120), "text": _cut(text)})
    try:
        world.write_ledger([row])
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.warning("BEEVERFORGE_TL_REQUEST_UNRECORDED card=%s (%s) — the request is answered "
                    "and its trace is missing", card, str(exc)[:120])
    return ident


def close_request(world, ident: str, answer: dict, *, card: str) -> None:
    """Record the answer to request `ident`: closed in the breath it is composed."""
    from beeverforge.memory.ledger import TL_REQUEST, close_by_observation, fold

    try:
        # BY ITS ID ALONE: the subject was cut and its spaces folded when the request opened, so
        # the ref the caller holds is not the subject a long or spaced ref was kept under.
        opened = next((x for x in fold(world.read_ledger())
                       if x.kind == TL_REQUEST and x.about == ident), None)
        if opened is None:
            log.warning("BEEVERFORGE_TL_REQUEST_UNRECORDED card=%s request=%s — the request's "
                        "opening is not in the ledger, so its answer is not kept", card, ident)
            return
        context = {**opened.context, "said": _cut(answer.get("said")),
                   "ok": "yes" if answer.get("ok") else "no", "at": world.now()}
        closing = close_by_observation(
            [replace(opened, context=context)],
            {(TL_REQUEST, opened.subject, opened.about): str(answer.get("outcome", ""))})
        world.write_ledger(closing)
    except Exception as exc:  # noqa: BLE001 — the answer stands; its trace is said missing
        log.warning("BEEVERFORGE_TL_REQUEST_UNRECORDED card=%s (%s) — the answer is given and "
                    "its trace is missing", card, str(exc)[:120])


def in_flight(rows, *, now: str) -> set[str]:
    """The cards with an ask to the Tech Lead still open and recent."""
    from beeverforge.memory.ledger import TL_REQUEST, waiting

    try:
        moment = datetime.fromisoformat(now)
    except ValueError:
        return set()
    out: set[str] = set()
    for loop in waiting(list(rows), kind=TL_REQUEST):
        try:
            age = moment - datetime.fromisoformat(loop.ts)
        except ValueError:
            continue
        if timedelta(0) <= age <= timedelta(minutes=IN_FLIGHT_MINUTES):
            out.add(loop.subject)
    return out


def requests(rows, *, limit: int = MAX_LISTED) -> list[dict]:
    """The requests kept, newest first, at most `limit` (never more than `MAX_LISTED`): what was
    asked, by whom, the Tech Lead's answer, whether it was done, and when."""
    from beeverforge.memory.ledger import TL_REQUEST, fold

    mine = sorted((x for x in fold(list(rows)) if x.kind == TL_REQUEST), key=lambda x: x.ts,
                  reverse=True)
    out = []
    for loop in mine[:max(1, min(int(limit), MAX_LISTED))]:
        ctx = loop.context or {}
        out.append({"id": loop.about, "kind": ctx.get("kind", ""), "card": loop.subject,
                    "by": ctx.get("by", ""), "text": ctx.get("text", ""),
                    "said": ctx.get("said", ""), "ok": ctx.get("ok") == "yes",
                    "outcome": loop.outcome, "at": loop.ts, "in_flight": loop.waiting})
    return out


# ── asking to queue ────────────────────────────────────────────────────────────────────────────

def _answer(ok: bool, outcome: str, said: str, **more) -> dict:
    return {"ok": ok, "outcome": outcome, "said": _cut(said, 1200), "position": None,
            "waits_for": [], "thread": "", **more}


async def ask_queue(world, card: str, *, by: str) -> dict:
    """The Tech Lead's answer to "queue this card" — see the module's table."""
    ref = _bare(card)
    ident = await asyncio.to_thread(open_request, world, kind=QUEUE, card=ref, by=by,
                       text=f"queue {_shown(ref)}")
    try:
        answer = await _queue(world, ref)
    except Exception:  # noqa: BLE001 — answered, never silent
        log.warning("BEEVERFORGE_TL_ASK_UNREAD kind=queue card=%s", ref, exc_info=True)
        answer = _answer(False, "unreadable", _say("board.unreadable", world.language))
    await asyncio.to_thread(close_request, world, ident, answer, card=ref)
    return {**answer, "request": ident}


def _position(world, ref: str) -> int | None:
    refs = [_bare(c.id) for c in world.todo()]
    return refs.index(ref) + 1 if ref in refs else None


async def _queue(world, ref: str) -> dict:
    lang = world.language
    shown = _shown(ref)
    ticket = await asyncio.to_thread(world.card, ref)
    if ticket is None:
        return _answer(False, "not-found", _say("board.not-found", lang, card=shown))
    place = await asyncio.to_thread(_position, world, ref)
    if place is not None:
        return _answer(True, "already", _say("board.already", lang, card=shown, n=place),
                       position=place)
    if await asyncio.to_thread(world.stage_of, ref) != "backlog":
        return _answer(False, "not-in-backlog", _say("board.not-in-backlog", lang, card=shown))
    verdict = await asyncio.to_thread(world.verdict, ticket)
    if verdict is not None:
        return await asyncio.to_thread(_refused, world, ticket, verdict)
    moved, why = await world.move_to_todo(ref)
    if not moved:
        return _answer(False, "not-moved", _say("board.not-moved", lang,
                                                 why=_cut(why, 160) or "no reason was given"))
    place = await asyncio.to_thread(_position, world, ref)
    return _answer(True, "queued", _say("board.queued", lang, card=shown, n=place or "?"),
                   position=place)


def questions_for(verdict, card, language) -> list[str]:
    """What the person is asked about a card the start check refused: one question per problem only
    a person can settle, in business words."""
    shown = _shown(getattr(card, "id", ""))
    out: list[str] = []
    abouts = verdict.about or ((),) * len(verdict.kinds)
    for kind, about in zip(verdict.kinds, abouts, strict=False):
        text = "; ".join(about) if about else shown
        if kind == "no_check":
            out.append(_say("board.q.no-check", language, criteria=text))
        elif kind == "uncited_material":
            out.append(_say("board.q.uncited", language, card=shown, material=text))
        elif kind == "manual_verify_unaccepted":
            out.append(_say("board.q.manual", language, criteria=text))
    return out[:MAX_QUESTIONS] or [_say("board.q.generic", language, card=shown,
                                        reason=verdict.reason)]


def unchecked(ticket, language):
    """The verdict of a card whose start check could not run: it says so, and refuses. A card is
    queued only on a check that ran and found nothing against it."""
    from beeverforge.techlead.sight import NotReady

    ref = _bare(getattr(ticket, "id", ""))
    return NotReady(ref=ref, title=str(getattr(ticket, "title", "") or ""),
                    reason=_say("board.unchecked", language, card=_shown(ref)),
                    kinds=(UNCHECKED,), about=((),))


def _refused(world, ticket, verdict) -> dict:
    """A card the start check refuses: the plain reason — and the person asked first when only a
    person can settle it."""
    lang = world.language
    ref = _bare(ticket.id)
    reason = verdict.reason
    if UNCHECKED in verdict.kinds:
        return _answer(False, "not-ready", reason)
    if not (set(verdict.kinds) & PERSON_KINDS):
        return _answer(False, "not-ready", _say("board.not-ready", lang, reason=reason))
    asked = world.ask_first(ticket, questions_for(verdict, ticket, lang))
    outcome = getattr(asked, "outcome", "")
    if outcome == "asked":
        thread = world.thread_of(ref)
        return _answer(False, "needs-person", _say("board.needs-person", lang, reason=reason),
                       thread=thread)
    if outcome == "answered":
        return _answer(False, "answered", _say("board.answered-by-record", lang,
                                                card=_shown(ref)))
    if outcome == "nobody":
        return _answer(False, "not-ready", _say("board.nobody", lang, reason=reason))
    return _answer(False, "not-ready", _say("board.not-ready", lang, reason=reason))


# ── asking to reorder ──────────────────────────────────────────────────────────────────────────

def _waits_of(card) -> set[str]:
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.runtime.waits import waits_of

    return {_shown(canonical_ref(w)) for w in waits_of(card)}


def _same(ref) -> str:
    """The one spelling two references to a card are compared by: a Jira key typed `dar-7` is
    `DAR-7`, and a repository's name is the same in any case."""
    return _shown(ref).upper()


def _violation(order: list[str], waits: dict[str, set[str]], moved: str) -> tuple[str, str] | None:
    """`(card, what it waits for)` for the first pair in `order` that puts a card before one it
    waits for, among those that involve `moved` — None when the order holds."""
    place = {_same(r): i for i, r in enumerate(order)}
    for here, ref in enumerate(order):
        for dep in sorted(waits.get(ref, ())):
            at = place.get(_same(dep))
            if at is not None and at > here and _same(moved) in (_same(ref), _same(dep)):
                return ref, order[at]
    return None


async def ask_reorder(world, card: str, *, before: str = "", after: str = "", by: str) -> dict:
    """The Tech Lead's answer to "move this card before / after that one" in the queue."""
    ref, other = _bare(card), _bare(before or after)
    side = "before" if before else "after"
    ident = await asyncio.to_thread(open_request, world, kind=REORDER, card=ref, by=by,
                       text=f"move {_shown(ref)} {side} {_shown(other)}" if other
                       else f"move {_shown(ref)}")
    try:
        answer = await _reorder(world, ref, other, side, bool(before) == bool(after))
    except Exception:  # noqa: BLE001 — answered, never silent
        log.warning("BEEVERFORGE_TL_ASK_UNREAD kind=reorder card=%s", ref, exc_info=True)
        answer = _answer(False, "unreadable", _say("board.unreadable", world.language))
    await asyncio.to_thread(close_request, world, ident, answer, card=ref)
    return {**answer, "request": ident}


async def _reorder(world, ref: str, other: str, side: str, ambiguous: bool) -> dict:
    lang = world.language
    queue = await asyncio.to_thread(world.todo)
    order = [_bare(c.id) for c in queue]
    if ambiguous or not other or other == ref or other not in order:
        return _answer(False, "invalid", _say("board.invalid", lang))
    if ref not in order:
        return _answer(False, "not-queued", _say("board.not-queued", lang, card=_shown(ref)))
    rest = [r for r in order if r != ref]
    at = rest.index(other) + (0 if side == "before" else 1)
    new = [*rest[:at], ref, *rest[at:]]
    if new == order:
        return _answer(True, "same", _say("board.same", lang, card=_shown(ref)),
                       position=order.index(ref) + 1)
    waits = {_bare(c.id): _waits_of(c) for c in queue}
    broken = _violation(new, waits, ref)
    if broken is not None:
        from beeverforge.runtime.waits import cause_of

        who, dep = broken
        # WHY IT WAITS, AND HOW TO CHANGE IT (#1025): the cause of the waiting card's decision
        waiting = next((c for c in queue if _bare(c.id) == who), None)
        cause = cause_of(waiting, language=lang, about=dep) if waiting is not None else None
        tail = f" {cause['said']}" if cause else ""
        if who == ref:
            return _answer(False, "waits", _say("board.waits", lang, card=_shown(ref),
                                                 dep=_shown(dep)) + tail,
                           waits_for=[_shown(dep)], waits_cause=cause)
        return _answer(False, "waits", _say("board.waits-after", lang, card=_shown(ref),
                                            dep=_shown(who)) + tail,
                       waits_for=[_shown(ref)], waits_cause=cause)
    applied, why = await world.reorder(new)
    if not applied:
        return _answer(False, "not-moved", _say("board.not-moved", lang,
                                                 why=_cut(why, 160) or "no reason was given"))
    key = "board.moved-before" if side == "before" else "board.moved-after"
    return _answer(True, "moved", _say(key, lang, card=_shown(ref), other=_shown(other)),
                   position=new.index(ref) + 1)
