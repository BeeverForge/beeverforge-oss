"""A card's share of the product role's promises, when the card is gone and when it is back
(ADR-0055 D10).

THE CARD IS GONE (`closed` as not delivered, `withdrawn`, `removed`): its questions close as
`cancelled`, and so does every delivery that waited on it alone. A delivery that spans several
cards loses this one — recorded on the loop as cancelled — and keeps waiting on the rest; it closes
when what REMAINS is delivered (`followup.delivered`), or as `cancelled` when nothing remains.

THE CARD IS BACK (`reopened`): the delivery it was cancelled from waits on it again. A loop the
cancellation had closed is opened anew from its context — the ledger never revives a closed loop
(`ledger.fold`), so the promise starts again as a new one, and says so by its new opening time.

The work stopped but the card stays (`discarded`, `skipped`, `stopped`) touches nothing here: the
promise is still possible and stays open, and the card line says the card is in the backlog.

THE CARD IS FILED, AND SOMEBODY IS OWED IT (`filed` carrying `owed`, #414): the delivery a reported
defect or a card asked for in a conversation is owed opens with the filing, through the card's
door — so it is recorded with the transition that made it, and a filing whose promise could not be
written is the hourly sweep's to open again.

THE CARD JOINS A REQUIREMENT'S PROMISE (`promised`, ADR-0055 amended 2026-10-04, #414): a
requirement's delivery spans several cards, some the breakdown reused rather than filed, so no one
card's filing is it. Every card of the breakdown carries the whole promise — the requirement's
subject, every card of it — through its own door, and the same `owe` opens it: the first card the
door admits, and every other finds it owed already.

THE FACTORY ASKS (`question_asked`, #414): the question it put to the requester on the card opens,
for the card-question sweep to close when the answer arrives (ADR-0048 §6).

THE CARD IS DELIVERED (`delivered`, or closed as finished work, #414): every delivery it completes
is announced to the conversation its requester asked in, closed, and its "did it work?" opened —
the one place a delivery is announced (`announce`), reached only through the door: a transition's
`Loops("deliver")` — the job's settle, the box's hand-back at its last stage, a person's close, a
close observed on the vendor's own screen — and the converge of a delivery a cancellation
narrowed (`Ports.deliver_what_remains`). The job's exit and the weekly sweep announced it beside
the door until #414; the sweep's second chance is the door's converge now.

THE RELEASE QUESTION (#448 slices 4 and 6): a change parked at its last gate is asked about in the
product's room by the hourly round, and of its requester in their own conversation once they were
told — two copies of one question. The round's `staged` opens them (`release_asked`); the verdict
that counts closes them (`release_answered`): `accepted` at the last gate closes the requester's
as worked, `stage_rejected` every copy as not worked, `released` every copy as worked. Asked and
answered beside the door until slice 6, by the round and the conversation's release gate.
"""

from __future__ import annotations

import logging
from dataclasses import replace

log = logging.getLogger("beeverforge.lifecycle.loops")

#: How a cancellation that left a delivery waiting on other cards says so in the record — the
#: hourly sweep reads it to see whether what remains is delivered already (`executor.converge`).
STILL_WAITING = "still waiting on the rest"


def _issues(loop) -> set[str]:
    from beeverforge.product.events import issues_of

    return issues_of(loop)


def _joined(cards: set[str]) -> str:
    return ",".join(sorted(cards))


def cancel(project, card: str) -> tuple[str, bool]:
    """Close what the product role promised about `card` alone, and take `card` out of what it
    shares. Returns what it did, as the record's outcome, and whether a delivery still waits on
    other cards — the one that may be due now (`Ports.loops`). Raises when the ledger cannot be
    written, so the sweep applies it again."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import (
        CANCELLED,
        CANCELLED_CARDS,
        CARD_QUESTION,
        DELIVERY,
        close_by_observation,
        fold,
    )
    from beeverforge.product.followup import cancelled_cards

    name = getattr(project, "name", "") or ""
    rows: list = []
    narrowed = closed = 0
    for loop in fold(loop_store.read(name)):
        if not loop.waiting:
            continue
        if loop.kind == CARD_QUESTION and _bare(loop.subject) == _bare(card):
            rows += close_by_observation([loop], {(loop.kind, loop.subject, loop.about):
                                                  CANCELLED})
            closed += 1
        elif loop.kind == DELIVERY and card in _issues(loop):
            gone = cancelled_cards(loop) | {card}
            ctx = {**(loop.context or {}), CANCELLED_CARDS: _joined(gone)}
            if _issues(loop) - gone:
                rows.append(replace(loop, context=ctx))      # still waiting, on the rest
                narrowed += 1
            else:
                # the ledger's own closer, over the loop as it now reads (which card went)
                rows += close_by_observation([replace(loop, context=ctx)], {
                    (loop.kind, loop.subject, loop.about): CANCELLED})
                closed += 1
    if not rows:
        return "nothing was promised about it", False
    if loop_store.write(name, rows) < len(rows):
        raise RuntimeError("the ledger did not take every row")
    return f"{closed} closed as cancelled, {narrowed} {STILL_WAITING}", bool(narrowed)


def owe(project, card: str, owed) -> str:
    """Open the delivery `card` is owed — `owed` is what its transition carried: the loop's
    subject and its context (who asked, and where, as `followup.delivered_to` keeps them; for a
    requirement, `issues`: every card of its breakdown, which `card` alone would not name). ONE
    LOOP PER SUBJECT, as it always was: a promise already waiting is not opened again, so a retried
    filing, the next card of the same requirement or the sweep applying it again opens nothing
    twice. Raises when the ledger cannot be written, so the sweep applies it again."""
    from beeverforge.adapters.board_db import now_iso
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import DELIVERY, open_loop, waiting

    name = getattr(project, "name", "") or ""
    subject = str((owed or {}).get("subject") or "")
    if not subject:
        return "nothing owed: the filing named no promise"
    if subject in {x.subject for x in waiting(loop_store.read(name)) if x.kind == DELIVERY}:
        return f"{subject} was owed already"
    context = {"issues": card, **{str(k): str(v) for k, v in
                                  dict((owed or {}).get("context") or {}).items()}}
    if loop_store.write(name, [open_loop(DELIVERY, subject, owner="product", ts=now_iso(),
                                         context=context)]) < 1:
        raise RuntimeError("the ledger did not take the promise")
    return f"{subject} owed"


def question(project, card: str, *, about: str, answered: bool) -> str:
    """Close the question the factory asked on `card` (`about` names which, `""` every one): as
    answered, or as cancelled when the card is gone and nobody will ever pick it up (#413)."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import CANCELLED, CARD_QUESTION, close_by_observation, fold

    name = getattr(project, "name", "") or ""
    open_now = [loop for loop in fold(loop_store.read(name))
                if loop.waiting and loop.kind == CARD_QUESTION
                and _bare(loop.subject) == _bare(card) and (not about or loop.about == about)]
    # THE LEDGER'S OWN CLOSER, never a hand-built closed row: `close_by_observation` is the one
    # place a loop is closed, and what keeps a settled outcome from being written twice
    rows = close_by_observation(open_now, {
        (x.kind, x.subject, x.about): "answered" if answered else CANCELLED for x in open_now})
    if not rows:
        return "no question was open on it"
    if loop_store.write(name, rows) < len(rows):
        raise RuntimeError("the ledger did not take every row")
    return f"{len(rows)} closed as {'answered' if answered else CANCELLED}"


def restore(project, card: str) -> str:
    """Put `card` back into the delivery it was cancelled from — the newest one per requirement."""
    from beeverforge.adapters.board_db import now_iso
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import CANCELLED, CANCELLED_CARDS, DELIVERY, fold, open_loop
    from beeverforge.product.followup import cancelled_cards

    name = getattr(project, "name", "") or ""
    newest: dict[tuple[str, str], object] = {}
    for loop in fold(loop_store.read(name)):
        if loop.kind != DELIVERY or card not in cancelled_cards(loop):
            continue
        if loop.waiting or loop.outcome == CANCELLED:
            key = (loop.subject, loop.about)
            if key not in newest or loop.ts > newest[key].ts:
                newest[key] = loop
    rows: list = []
    for loop in newest.values():
        gone = cancelled_cards(loop) - {card}
        ctx = {k: v for k, v in (loop.context or {}).items() if k != CANCELLED_CARDS}
        if gone:
            ctx[CANCELLED_CARDS] = _joined(gone)
        rows.append(replace(loop, context=ctx) if loop.waiting else
                    open_loop(DELIVERY, loop.subject, owner=loop.owner, about=loop.about,
                              ts=now_iso(), context=ctx))
    if not rows:
        return "nothing had been cancelled about it"
    if loop_store.write(name, rows) < len(rows):
        raise RuntimeError("the ledger did not take every row")
    return f"{len(rows)} waiting on it again"


def ask(project, card: str, *, about: str, context: dict) -> str:
    """Open the question the factory just put to `card`'s requester (ADR-0048 §5): `about` is the
    question's hash, `context` what the sweep that reads the answer needs — who was asked, by
    whom, when, about which files. The same question already waiting is not opened twice, so the
    sweep applying this again opens nothing. Raises when the ledger cannot be written."""
    from beeverforge.adapters.board_db import now_iso
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import CARD_QUESTION, open_loop, waiting

    name = getattr(project, "name", "") or ""
    subject = _bare(card)
    if any(x.subject == subject and x.about == about
           for x in waiting(loop_store.read(name), kind=CARD_QUESTION)):
        return "already waiting on an answer"
    # THE ASKER'S CLOCK, NOT THIS ONE: the sweep reads only what was said on the card after the
    # question was asked, and the loop's opening time is that moment
    ts = str(context.get("asked_at") or "") or now_iso()
    if loop_store.write(name, [open_loop(CARD_QUESTION, subject, owner="techlead", about=about,
                                         ts=ts, context=dict(context))]) < 1:
        raise RuntimeError("the ledger did not take the question")
    return "1 opened"


def announce_what_it_completes(project, card: str, *, title: str = "") -> str:
    """What `card`, now delivered, completes (#414): every open delivery that waits on this card, or
    on the card it was split from (a split card's delivery is its parent's,
    `triage.delivered_numbers`), and whose work is ALL delivered, is announced (`announce`). Cheap
    when there is nothing to say — the ledger is read first, and the board only when such a
    delivery is open.

    ONLY WHAT THIS CARD COMPLETES, recorded once per card: a delivery due on cards none of which is
    this one is not its transition's to say — a card closed beside the door is said when the door
    sees it (`observe`), and a delivery a cancellation narrowed is said by the door's converge
    (`Ports.deliver_what_remains`). Announcing them here would put another card's news on this
    card's record, and make every delivery the hidden catch-all the weekly sweep was.

    RAISES WHEN NOTHING COULD BE DECIDED OR SAID — the board could not be read, or the
    conversation did not take a due announcement — so the door's converge applies it again, on
    the hourly round and the weekly sweep, where a weekly catch-all beside the door used to be the
    only second chance."""
    from beeverforge.contracts.refs import split_parent_of
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import DELIVERY, waiting
    from beeverforge.product import events

    if not events._speaks(project):
        return "nobody to tell: the project has no product role"
    name = getattr(project, "name", "") or ""
    mine = {_bare(card), split_parent_of(title)} - {""}
    if not any(x.kind == DELIVERY and events.issues_of(x) & mine
               for x in waiting(loop_store.read(name), owner=events.OWNER)):
        return "nothing was promised about it"
    delivered = events._delivered_now(project)
    if delivered is None:
        raise RuntimeError("the board could not be read to see what it delivered")
    written, missed = announce(project, delivered=delivered, cards=mine)
    if missed:
        raise RuntimeError(f"{missed} announcement(s) the conversation did not take")
    closed = sum(1 for x in written if x.kind == DELIVERY)
    return f"{closed} announced" if closed else "nothing it completes is due yet"


def announce(project, *, delivered: set[str], cards: set[str] | None = None) -> tuple[list, int]:
    """ANNOUNCE EVERY OPEN DELIVERY WHOSE WORK IS ALL DELIVERED — of those that wait on `cards`,
    when a card's transition asks (`announce_what_it_completes`); of all of them, when nothing is
    left to ask (a delivery a cancellation narrowed, `Ports.deliver_what_remains`). Returns the
    rows written — each delivery closed, and the acceptance loop its announcement opened — and how
    many due ones were NOT announced (the conversation did not take one, or another telling held
    the lock).

    TO ITS REQUESTER'S CONVERSATION, the one recorded on the loop (`conversation`), else the room.
    The sentence is the one the sweep always said — the requirement's or the fix's — with the "did
    it work?" whose answer closes the acceptance loop (ADR-0025).

    UNDER THE TELLING LOCK, RE-READ INSIDE IT: whoever comes second finds the loop closed and says
    nothing. The loop closes only once the door TOOK the announcement — one it did not take stays
    open for the next telling (ADR-0021: closed on observation, never on self-report). Moved here
    from `events.deliver` (#414): the delivery's loop is the card's promise, and closes with it.

    `delivered` IS THE BOARD'S ANSWER, and the board is one repository: what a waiting delivery
    names in another repository of the product is asked here (`events._delivered_elsewhere`), for
    every caller, BEFORE the lock — a read of the forge is seconds, and the lock is what every
    other telling waits on (#492)."""
    from datetime import UTC, datetime

    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import DELIVERY, close_by_observation, waiting
    from beeverforge.product import events, followup, last_asked

    if not events._speaks(project):
        return [], 0
    delivered = set(delivered or ()) | events._delivered_elsewhere(project, set(delivered or ()))
    if not delivered:
        return [], 0
    name = getattr(project, "name", "") or ""
    agent = events._agent(project)
    corpus = _corpus_if_filed(project, delivered)
    # A DELIVERED DOCUMENT IS NAMED, AND WHERE TO READ IT (K8) — read before the lock, as the
    # corpus is: the board and the forge are seconds each, and every other telling waits on it
    named = _documents_of_what_is_due(project, delivered, cards)
    # ON A SESSION PROJECT THE SESSION SAYS IT (#1292), composed HERE, before the lock: a model
    # turn is minutes, and every other telling waits on the lock
    said_by_it = _news_of_what_is_due(project, delivered, cards, named, corpus)
    written: list = []
    missed = 0
    try:
        with events._held(project, required=False):
            open_now = waiting(loop_store.read(name), owner=events.OWNER)
            # ALL OF ITS WORK, NEVER SOME — the one rule for it (`followup.delivered`)
            due = followup.delivered(open_now, delivered)
            for loop in [x for x in open_now if (x.kind, x.subject, x.about) in due
                         and (cards is None or events.issues_of(x) & cards)]:
                where = (str((loop.context or {}).get("conversation") or "")
                         or events.room_of(project))
                # IN THE LANGUAGE OF THE CONVERSATION IT IS TOLD IN (2026-12-13)
                language = events.language_of(project, where)
                said_of = named.get(loop.key) or loop
                text = said_by_it.get(loop.key) or (
                    followup.delivered_text(said_of, agent_name=agent, language=language,
                                            corpus=corpus)
                    + followup.acceptance_question(loop, agent_name=agent, language=language))
                # THE LINE ASKS THIS ACCEPTANCE (K2): a bare yes right after it answers it
                if not events._tell(project, id=events._event_id(events.DELIVERED, project,
                                                                  *loop.key),
                                    conversation=where, text=text,
                                    asks=last_asked.mark(last_asked.ACCEPTANCE, loop.subject)):
                    missed += 1
                    continue
                rows = close_by_observation([loop], {(DELIVERY, loop.subject, loop.about):
                                                     "delivered"})
                asked = followup.acceptance_of(
                    replace(loop, context={**(loop.context or {}), "channel": where}),
                    ts=datetime.now(UTC).isoformat())
                # THE ACCEPTANCE LIVES WHERE IT WAS ASKED: its conversation, and whom it is for
                # as the delivery recorded them — a digest (`agenda.audience`)
                whom = str((loop.context or {}).get("requester") or "")
                rows.append(replace(asked, context={
                    **(asked.context or {}), "conversation": where,
                    **({"requester": whom} if whom else {})}))
                loop_store.write(name, rows)
                written += rows
    except TimeoutError as exc:
        log.warning("[%s] another telling held the lock past %ss (%s) — the deliveries it did not "
                    "announce stay open for the next", name, events._WAIT_SECONDS, exc)
        missed = max(missed, 1)
    return written, missed


def _news_of_what_is_due(project, delivered: set[str], cards: set[str] | None, named: dict,
                         corpus) -> dict[tuple, str]:
    """`{loop key: what is announced}` for each delivery due now (#1292): what the conversation's
    own session wrote of it, or, when it could not in time, the platform's sentence with the
    requirement's title beside its number. Never raises.

    THE SAME EVENT ID, ONCE: the text only changes WHO WROTE IT. What the door dedups on
    (`events._event_id`) and what the line asks (`last_asked`) are decided where it is told."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import waiting
    from beeverforge.product import events, followup
    from beeverforge.roles import news

    out: dict[tuple, str] = {}
    try:
        open_now = waiting(loop_store.read(getattr(project, "name", "") or ""), owner=events.OWNER)
        due = followup.delivered(open_now, delivered)
        mine = [x for x in open_now if (x.kind, x.subject, x.about) in due
                and (cards is None or events.issues_of(x) & cards)]
    except Exception as exc:  # noqa: BLE001 — the platform's own sentences are told, said here
        log.warning("BEEVERFORGE_NEWS_UNREAD [%s] the deliveries due now could not be read for "
                    "the session to tell (%s)", getattr(project, "name", "?"), str(exc)[:160])
        return {}
    agent = events._agent(project)
    for loop in mine:
        try:
            where = (str((loop.context or {}).get("conversation") or "")
                     or events.room_of(project))
            language = events.language_of(project, where)
            said_of = named.get(loop.key) or loop
            wide = corpus if corpus is not None else _corpus_of(project)
            found = followup.requirement_of(loop, wide)
            title = found.title if found is not None else ""
            text = news.write(project, conversation=where,
                              event_id=events._event_id(events.DELIVERED, project, *loop.key),
                              facts=_facts_of(project, said_of, title=title, language=language))
            # THE PLATFORM'S OWN SENTENCE ASKS WHETHER IT WORKS, as the session's does: the line is
            # recorded as asking it, and a yes to it closes the delivery
            out[loop.key] = text or (
                followup.delivered_text(said_of, agent_name=agent, language=language, corpus=wide,
                                        title=title)
                + followup.acceptance_question(loop, agent_name=agent, language=language))
        except Exception as exc:  # noqa: BLE001 — this one is told as the platform always told it
            log.warning("BEEVERFORGE_NEWS_UNREAD [%s] what delivery %s means for its person could "
                        "not be gathered (%s)", getattr(project, "name", "?"), loop.subject,
                        str(exc)[:160])
    return out


def _corpus_of(project):
    """The product's corpus, or None when it cannot be read. Never raises."""
    try:
        from beeverforge.product.module import ProductModule

        ctx = ProductModule(project).context()
        return ctx.corpus if ctx.available else None
    except Exception as exc:  # noqa: BLE001 — the news goes out without the requirement's title
        log.info("BEEVERFORGE_NEWS_CORPUS_UNREAD [%s] (%s)", getattr(project, "name", "?"),
                 str(exc)[:160])
        return None


def _facts_of(project, loop, *, title: str, language) -> object:
    """What the platform knows of a delivery, for the session that tells it (`roles/news.py`): what
    was asked for, the cards, where it is tried or read, since when, and what it needs from them."""
    from datetime import UTC, datetime

    from beeverforge.product import events, followup
    from beeverforge.roles import news

    marks = loop.context or {}
    refs = events.issues_of(loop)
    if marks.get("defect"):
        asked = ("a fault they reported" + (f": “{marks['title']}”" if marks.get("title") else ""))
    elif marks.get("ticket"):
        asked = ("a small change they asked for"
                 + (f": “{marks['title']}”" if marks.get("title") else ""))
    else:
        asked = f"requirement {loop.subject}" + (f", “{title}”" if title else "")
    ordered = sorted(refs)
    where = []
    for ref in ordered:
        link = events._where_to_try(project, ref)
        if link and link not in where:
            where.append(link)
    documents = followup.documents_line(loop, language=None).strip()
    titles, built = _delivery_cards(project, refs, followup.cancelled_cards(loop))
    return news.Facts(
        reached=_how_far_it_got(project, built),
        asked=asked, cards=[f"{ref} {titles.get(ref, '')}".strip() for ref in ordered],
        where="; ".join(where) + (f" {documents}" if documents else ""),
        since=f"{datetime.now(UTC):%Y-%m-%d %H:%M} UTC, every card of it is done",
        needs=("they are to say whether it works, when they have tried it. Ask them that, last, "
               "and ask nothing else: a bare yes to your message closes this delivery."),
        language=str(language or ""))


#: What the role is told of how far a delivery got, when its cards passed stages after the merge.
#: IT UNDOES WHAT THE MERGE SAID (#21): the conversation was told then that the change still had
#: stages to pass, and with nothing newer the role said so again of a change already released.
_NOTHING_LEFT = ("nothing is left for it to pass, whatever was said here before about stages or a "
                 "release still to come")
_RELEASED = ("it was released and is live: the people who use the product have it now, and "
             f"{_NOTHING_LEFT}")
_THROUGH_ITS_STAGES = ("it passed every stage this project declares after a change goes in: "
                       f"{_NOTHING_LEFT}")


def _delivery_cards(project, refs: set[str],
                    cancelled: set[str]) -> tuple[dict[str, str], set[str]]:
    """Read one board for both the titles and the parts of split cards, once per delivery."""
    from beeverforge.product.board import read_board
    from beeverforge.product.triage import delivery_cards

    try:
        tickets, error = read_board(project, limit=0)
    except Exception as exc:  # noqa: BLE001 — unread, the cards are those the delivery names
        log.info("BEEVERFORGE_DELIVERY_BOARD_UNREAD [%s] the board could not be read for the parts "
                 "of a delivery's cards (%s)", getattr(project, "name", "?"), str(exc)[:160])
        return {}, refs - cancelled
    titles, built = delivery_cards(refs, cancelled, tickets or [])
    # A partial board still identifies known splits, but the title lookup withholds its titles.
    return ({} if error else titles), built


def _how_far_it_got(project, built: set[str]) -> str:
    """Report only the stages the records of all cards that built the delivery confirm."""
    from beeverforge.lifecycle import reading
    from beeverforge.runtime import endings

    got = {reading.how_far_it_got(endings.history_of(project, ref)) for ref in built}
    if not got or "" in got or got == {reading.MERGED}:
        return ""
    return _RELEASED if got == {reading.RELEASED} else _THROUGH_ITS_STAGES


def with_its_documents(project, loop):
    """`loop` with the documents its cards DELIVERED — `documents` (their paths), `documents_at`
    (where a person reads each, "" for one with no page) and `documents_only` ("1" when every card
    of it delivered documents and nothing else: filed, never live) — or `loop` as it is for a
    delivery of code. Anything unread leaves the sentence without them, said in the log. Never
    raises.

    WHAT THE CHANGE DELIVERED, NEVER WHAT THE CARD NAMES (2026-12-13): a card that named a model to
    follow was announced as having delivered it. In the code repository the files are the merged
    change's own (`lifecycle.delivered`), each linked to the file at the merged commit and
    never to the pull request; a change whose files cannot be read names none.

    A DOCUMENT FILED INTO THE PRODUCT'S CONTEXT REPOSITORY (T7) is found first, by the card that
    delivered it (`provenance.delivered_by`), each with the link where a person reads it
    (`delivery.document_link`): no pull request carried it."""
    from dataclasses import replace

    from beeverforge.lifecycle import delivered as change
    from beeverforge.product import events
    from beeverforge.product.readiness import document_in_the_repository

    try:
        from beeverforge.contracts.refs import canonical_ref
        from beeverforge.product.board import read_board
        from beeverforge.product.delivery import document_link

        tickets, error = read_board(project, limit=0)
        if error:
            # AN UNREADABLE BOARD IS NOT A BOARD OF CARDS THAT DELIVERED NO DOCUMENT
            log.info("BEEVERFORGE_DELIVERY_BOARD_UNREAD [%s] the board could not be read for the "
                     "documents a delivery delivered (%s)", getattr(project, "name", "?"),
                     error[:160])
        # THE BOARD'S OWN SHAPE (`product.triage.Ticket`): a `number` and the card's raw `body`,
        # with no `id` and none of the parsed fields. Keyed by its number; read as the pipeline
        # reads a card, from its body
        by_ref = {canonical_ref(t.number): t for t in tickets or []}
        read_at: dict[str, str] = {}
        only = True
        for ref in sorted(events.issues_of(loop)):
            filed = _filed_by(project, ref)
            for path in filed:
                read_at.setdefault(path, document_link(project.name, path))
            if filed:
                continue
            ticket = _as_the_pipeline_reads_it(by_ref.get(canonical_ref(ref)))
            if ticket is None or not document_in_the_repository(ticket):
                only = False
                continue
            delivered = change.what_a_change_delivered(project, ref)
            only = only and delivered is not None and delivered.only_documents
            for path, where in (delivered.documents if delivered is not None else {}).items():
                read_at.setdefault(path, where)
        if not read_at:
            return loop
        return replace(loop, context={**(loop.context or {}), "documents": ",".join(read_at),
                                      "documents_at": ",".join(read_at.values()),
                                      **({"documents_only": "1"} if only else {})})
    except Exception as exc:  # noqa: BLE001 — the announcement goes out without them, said here
        log.info("BEEVERFORGE_DELIVERY_DOCUMENTS_UNREAD the documents a delivery of %s delivered "
                 "could not be read (%s)",
                 getattr(project, "name", "?"), str(exc)[:160])
        return loop


def _documents_of_what_is_due(project, delivered: set[str],
                              cards: set[str] | None) -> dict[tuple, object]:
    """`{loop key: the loop with its documents}` for each delivery due now — of those that wait on
    `cards`, when a card's transition asks. {} when the ledger cannot be read: the announcement
    reads it again, under its lock, and says so there."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import waiting
    from beeverforge.product import events, followup

    try:
        open_now = waiting(loop_store.read(getattr(project, "name", "") or ""), owner=events.OWNER)
        due = followup.delivered(open_now, delivered)
        return {x.key: with_its_documents(project, x) for x in open_now
                if (x.kind, x.subject, x.about) in due
                and (cards is None or events.issues_of(x) & cards)}
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.info("BEEVERFORGE_DELIVERY_DOCUMENTS_UNREAD [%s] the deliveries due now could not be "
                 "read for their documents (%s)", getattr(project, "name", "?"), str(exc)[:160])
        return {}


def _as_the_pipeline_reads_it(card):
    """A card of the board (`product.triage.Ticket`) as the pipeline's `Ticket`, parsed from its
    body — or None for no card, or a body that cannot be parsed (said in the log)."""
    if card is None:
        return None
    from beeverforge.adapters.tracker.parse import parse_ticket_body

    try:
        return parse_ticket_body(id=str(card.number), title=card.title, body=card.body or "",
                                 repo="")
    except Exception as exc:  # noqa: BLE001 — said; the announcement goes out without it
        log.info("BEEVERFORGE_DELIVERY_CARD_UNREAD the card %s could not be read for the "
                 "documents it delivered (%s)", card.number, str(exc)[:160])
        return None


def _filed_by(project, ref: str) -> list[str]:
    """What card `ref` filed into the product's context repository (T7) — `[]` when nothing, or
    when the record of it cannot be read (said in the log): the announcement then names what the
    board says instead."""
    from beeverforge.product.documents import provenance
    from beeverforge.product.key import product_key

    try:
        return provenance.delivered_by(product_key(project), ref)
    except Exception as exc:  # noqa: BLE001 — said; the board's reading stands
        log.info("BEEVERFORGE_DELIVERY_FILED_UNREAD what %s filed into %s's context repository "
                 "could not be read (%s)", ref,
                 getattr(project, "name", "?"), str(exc)[:160])
        return []


def _corpus_if_filed(project, delivered: set[str]):
    """The product's corpus when a delivery due now recorded the requirement it was filed from —
    what tells whether that requirement is gone, so it is announced as it was filed and never by a
    number another text may carry now (#490, `followup.delivered_text`). Read BEFORE the telling
    lock, as `_delivered_elsewhere` is (#492). None when no due delivery recorded one, or when the
    corpus cannot be read: the delivery is announced as it always was. Never raises."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import waiting
    from beeverforge.product import events, followup

    try:
        open_now = waiting(loop_store.read(getattr(project, "name", "") or ""), owner=events.OWNER)
        due = followup.delivered(open_now, delivered)
        if not any(followup.filed_from(x)[0] for x in open_now
                   if (x.kind, x.subject, x.about) in due):
            return None
        from beeverforge.product.module import ProductModule

        ctx = ProductModule(project).context()
        return ctx.corpus if ctx.available else None
    except Exception as exc:  # the announcement goes out as it always did
        log.info("[%s] the corpus was not read for the announcement (%s)",
                 getattr(project, "name", "?"), exc)
        return None


def release_asked(project, card: str, asked: dict, *, theirs: bool) -> str:
    """Open a copy of the release question the round asked about `card` (#448 slice 4, through the
    card's door since slice 6) — the ROOM's, once its question landed; or, with `theirs`, the
    REQUESTER's, in their own conversation, only once they were told the change is theirs to try
    for this run (`events.told_at_the_stage`). `asked` is what the round's `staged` carried: when
    it asked (`asked_at`, the question's identity on both copies), where to look, which run, the
    requirement behind it, the room.

    THEIR COPY ONCE PER RUN: a copy of theirs already asked for this run — open, or closed by a
    verdict — is never asked again by a later asking of the room, as the round never re-told them.
    A copy already opened at this asking is not opened twice, so the sweep applying this again
    opens nothing. Raises when the ledger cannot be written, so the sweep applies it again."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import ACCEPTANCE, fold
    from beeverforge.product import events, followup

    name = getattr(project, "name", "") or ""
    issue, ts = _bare(card), str(asked.get("asked_at") or "")
    if not ts:
        return "nothing asked: the round said no time"
    run = str(asked.get("run") or "")
    room = str(asked.get("room") or "") or events.room_of(project)
    rows = loop_store.read(name)
    mine = [x for x in fold(rows)
            if x.kind == ACCEPTANCE and _bare(followup.is_release(x)) == issue]
    conversation = requester = ""
    if not theirs:
        if any(x.ts == ts and not (x.context or {}).get("conversation") for x in mine):
            return "the room was asked already"
    else:
        if not events.told_at_the_stage(project, card=issue, run=run):
            return "not asked: they were not told it is theirs to try"
        if any((x.context or {}).get("conversation")
               and str((x.context or {}).get("run") or "") == run for x in mine):
            return "they were asked already for this run"
        conversation, requester = events.requester_of(project, issue, rows=rows)
        if not conversation:
            return "not asked: nobody's conversation is known"
    loop = followup.release_of(issue, channel=room, ts=ts,
                               requirement=str(asked.get("requirement") or ""),
                               where=str(asked.get("where") or ""), conversation=conversation,
                               requester=requester, run=run)
    if loop_store.write(name, [loop]) < 1:
        raise RuntimeError("the ledger did not take the question")
    return "asked them" if theirs else "asked the room"


def release_answered(project, card: str, verdict: str) -> str:
    """Close every open copy of the release question about `card` with the verdict that counted
    (#448 slice 4, through the card's door since slice 6) — `worked` or `did-not-work`, the room's
    and the requester's in ONE write: one release asked in two places is answered once. And
    `theirs-worked`: only the copies asked of the requester, as worked — their yes recorded where
    their word does not release it, and the room's left open for whoever does.

    The ledger is read here, never taken from the caller: another turn may have closed a copy in
    between, and `close_by_observation` then appends nothing — a settled outcome is never
    rewritten. Raises when the ledger cannot be written, so the sweep applies it again."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import ACCEPTANCE, close_by_observation, waiting
    from beeverforge.product import followup

    name = getattr(project, "name", "") or ""
    issue = _bare(card)
    only_theirs = verdict == "theirs-worked"
    said = "worked" if only_theirs else verdict
    open_now = [x for x in waiting(loop_store.read(name), owner=followup.OWNER)
                if x.kind == ACCEPTANCE and _bare(followup.is_release(x)) == issue
                and (not only_theirs or (x.context or {}).get("conversation"))]
    rows = close_by_observation(open_now, {(x.kind, x.subject, x.about): said for x in open_now})
    if not rows:
        return "no question about its release was open"
    if loop_store.write(name, rows) < len(rows):
        raise RuntimeError("the ledger did not take every row")
    return f"{len(rows)} closed as {said}"


def _bare(ref: str) -> str:
    from beeverforge.contracts.refs import canonical_ref

    return canonical_ref(ref)
