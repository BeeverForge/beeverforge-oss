"""The Tech Lead asks the product role first, and the person only what the record cannot settle
(ADR-0048 as amended, flow v2 S4) — the half that fetches and writes.

`knowledge/ask.py` decides (pure). This module carries it out for one card: put each question to the
product role (one round, bounded per requirement), keep an answer only when the record holds what it
quotes, write what was settled on the card, and put the rest to the requester as ONE comment through
the card's door — the same mechanics the gather uses (a marker first, a park, a loop the hourly
sweep closes, one chase at 48 hours).

THREE WAYS IN, ONE FUNCTION (`ask_first`): a card S1 returned for material the builder cannot open,
a card the sizer found unclear, and a job parked for the requirement. It does not depend on
`okf_gate` or on `preflight.gather`; the question before the work is on by default.

IT NEVER RAISES, and every way it could not ask is said in `Asked.degraded` and in the log — the
caller then does what it did before this existed.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass

from beeverforge.adapters.abilities import TRACKER
from beeverforge.knowledge import ask as knowledge_ask
from beeverforge.knowledge import gather as g
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.asks")

#: ROUNDS THE LEDGER DID NOT TAKE, kept in this process by project until a write takes them (#1086):
#: read with the ledger, so `once` and the bounds still count them and the hourly trigger does not
#: put the same question again, and written again with that project's next rounds. A restart loses
#: them, which the log line of the failed write already says.
_UNCOUNTED: BoundedDict[str, list] = BoundedDict(256)
#: the rows kept per project, the newest: a ledger that stays down forgets the oldest of them
UNCOUNTED_ROWS = 200

#: `ask_first`'s trigger for the question of a card whose change waits for a person's merge
#: (`product/action_sessions.py::AT_THE_MERGE`).
AT_THE_MERGE = "merge"

#: How the questions of one card ended.
ANSWERED = "answered"      # the record settled everything: the card carries it and is back in TO-DO
ASKED = "asked"            # the rest waits on the requester, on the card, and the card is parked
NOBODY = "nobody"          # nobody this tracker can notify: nothing was parked, the caller decides
DID_NOT_ASK = "did-not-ask"  # nothing was done (already asked, or it could not be)


@dataclass
class Asked:
    outcome: str = DID_NOT_ASK
    answered: int = 0
    asked: int = 0
    note: str = ""
    #: why a step that should have landed did not (the caller logs it; the card says it)
    degraded: str = ""

    @property
    def took_the_card(self) -> bool:
        """Whether the card is no longer the caller's: requeued settled, or waiting on a person."""
        return self.outcome in (ANSWERED, ASKED)


class Role:
    """What `ask_first` needs of the product role: put a question, read the record. The real one is
    built by `po_role`; a test hands its own."""

    def consult(self, question: str, context: str):  # pragma: no cover — the protocol
        raise NotImplementedError

    def entries(self) -> list:  # pragma: no cover — the protocol
        raise NotImplementedError


@contextmanager
def po_role(project):
    """The product role through the engine's door (`engine.consult`: the factory's own question is
    never a person's turn), and the record it answers from, read from the same module."""
    from beeverforge.product import engine
    from beeverforge.product.module import ProductModule

    module = ProductModule(project, via="api")

    class _Real(Role):
        def consult(self, question: str, context: str):
            return engine.consult(project, question, context=context, module=module)

        def entries(self) -> list:
            return _record_entries(module)

    try:
        yield _Real()
    finally:
        engine.release(module)


def _record_entries(module) -> list:
    """The record as entries: requirements' decisions and criteria, the glossary, the documents."""
    ctx = module.context()
    if not ctx.available:
        return []
    documents: list[tuple[str, str]] = []
    root = getattr(ctx, "docs_path", "") or ""
    if root:
        from pathlib import Path

        from beeverforge.product.documents.ingest import documents_in

        try:
            every = documents_in(Path(root))
            if len(every) > knowledge_ask.MAX_DOCUMENTS:
                log.warning("BEEVERFORGE_ASK_RECORD_PARTIAL: %d documents, of which %d are read "
                            "(MAX_DOCUMENTS)", len(every), knowledge_ask.MAX_DOCUMENTS)
            for path in every[:knowledge_ask.MAX_DOCUMENTS]:
                here = Path(root) / path
                if here.suffix.lower() not in (".md", ".txt", ".rst") or here.is_symlink():
                    continue
                if path.startswith(f"{ctx.requirements_dir}/"):
                    continue    # the requirements are entries already
                raw = here.read_bytes()
                if len(raw) > knowledge_ask.MAX_DOCUMENT_BYTES:
                    log.warning("BEEVERFORGE_ASK_RECORD_PARTIAL: %s is %d bytes, of which %d "
                                "are read (MAX_DOCUMENT_BYTES)", path, len(raw),
                                knowledge_ask.MAX_DOCUMENT_BYTES)
                documents.append((path, raw[:knowledge_ask.MAX_DOCUMENT_BYTES]
                                  .decode("utf-8", errors="replace")))
        except OSError as exc:
            log.warning("BEEVERFORGE_ASK_RECORD_PARTIAL: could not read every document (%s) — "
                        "answered from the rest", str(exc)[:120])
    return knowledge_ask.record_of(ctx.corpus, ctx.domain, documents)


def _where(judged_citation, lang: str) -> str:
    from beeverforge.techlead import voice as tl_voice

    return tl_voice.say(tl_voice.NARRATION, f"ask.where.{judged_citation.kind}", lang,
                        ref=judged_citation.ref)


def _facts(question: str, judged, lang: str) -> str:
    """One question and what the record says about it, as the blockquote line the card carries."""
    from beeverforge.techlead import voice as tl_voice

    passages = "; ".join(f'"{c.quote}" ({_where(c, lang)})' for c in judged.citations)
    return tl_voice.say(tl_voice.NARRATION, "ask.card-qa", lang, question=question, answer=passages)


def ask_first(project, tracker, ticket, questions: list[str], *, trigger: str, lang: str = "",
              repo: str = "", role_factory: Callable | None = None, comment: Callable | None = None,
              now: Callable[[], str], event_id: Callable[[str], str] = lambda name: "",
              poster: str = "", once: bool = False, ledger_read: Callable | None = None,
              ledger_write: Callable | None = None, group: str = "",
              park: bool = True, asked_of: tuple[str, ...] = (), proposed: str = "") -> Asked:
    """Put `questions` about `ticket` to the product role, then to the requester what it could not
    settle from the record. `once` asks nothing about a question that was ever put (a trigger that
    is looked at every hour must not ask every hour).

    WHAT IS ASKED OF A PERSON IS ALSO A CONVERSATION (#1033): beside the card's
    comment, the question opens — or reopens — a needs-action conversation bound to it
    (`product/action_sessions.py`), in `group` (`now`: a card is stopped; `soon`: a queued card is
    expected to stop; `gate`: a card was not accepted into To do). `park=False` is the question
    asked of a card that is still in Backlog (the Tech Lead was asked to queue it): the door does
    not take that card to a park, nothing waits on the card for an answer, and the conversation is
    where it is answered. `asked_of` puts the question to those people instead of the card's
    requester — the product admins, for a card whose refinement came back twice
    (`runtime/endings.py`): each is mentioned on the card, and the conversation names the first.
    `trigger` `AT_THE_MERGE`, with `park=False`, is the question of a card whose change waits for a
    person's merge: the card stays at its gate, and its words say so.
    `proposed` is a proposed wording of the card's correction (ready-before-the-lane): the
    conversation is seeded with it, and the person's yes is what writes it on the card.

    ORDER: the rounds (counted in the ledger), what was settled written on the card, then — the
    card's door, `question_asked` — ONE comment to the requester, the park and the loop."""
    from beeverforge.contracts.ticket import tracker_requester_of
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import CARD_QUESTION, waiting
    from beeverforge.product import readiness
    from beeverforge.techlead import voice as tl_voice

    read = ledger_read or loop_store.read
    write = ledger_write or loop_store.write
    say = comment or tracker.comment
    bare = str(ticket.id).strip().lstrip("#")
    key = knowledge_ask.requirement_key(readiness.requirement_of(ticket), bare)
    requirement = readiness.requirement_of(ticket)
    wanted = [" ".join(str(q).split()) for q in questions if str(q).strip()][:g.QUESTIONS_PER_CARD]
    if not wanted:
        return Asked(note="nothing to ask")
    try:
        # AN UNREADABLE LEDGER IS NOT AN EMPTY ONE HERE: the real store reads as `[]` for everybody
        # else, and every question ever put would be put again (`unreadable_raises`)
        with loop_store.unreadable_raises():
            rows = list(read(project.name))
    except Exception as exc:  # noqa: BLE001 — an unreadable ledger cannot count the bounds
        log.warning("BEEVERFORGE_ASK_NO_LEDGER: could not read the ledger of %s (%s) — not asking",
                    project.name, str(exc)[:120])
        return Asked(degraded=f"ledger: {str(exc)[:120]}")
    pending = list(_UNCOUNTED.get(project.name) or [])
    rows += pending

    settled: list[tuple[str, object]] = []
    to_person: list[tuple[str, object]] = []
    rounds: list = []
    # A CARD THAT WAITS FOR A PERSON'S ACCEPTANCE OF VERIFYING IT BY HAND IS NEVER ANSWERED FROM THE
    # RECORD: acceptance is a person's act, written as `manual_verify_accepted_by`, and what the
    # record says about the card's text settles nothing of it (`readiness.MANUAL_UNACCEPTED`)
    by_hand = _waits_for_acceptance(ticket)
    try:
        with (role_factory or po_role)(project) as role:
            record = None
            for question in wanted:
                qhash = g.question_hash([question])
                had = knowledge_ask.had_its_round(rows + rounds, bare, qhash)
                if once and had:
                    return Asked(note="already asked")
                if by_hand or not knowledge_ask.goes_to_the_role(rows + rounds, key=key,
                                                                 card=bare, qhash=qhash):
                    to_person.append((question, None))
                    if once:
                        # a mark that the question was put, or the hourly trigger asks it again
                        rounds += _counted_round(bare, qhash, knowledge_ask.PO_NOT_CONSULTED,
                                                 key=key, trigger=trigger, question=question,
                                                 ts=now())
                    continue
                try:
                    answer = role.consult(
                        question + "\n\n" + tl_voice.say(
                            tl_voice.NARRATION, "ask.po-instruction", lang,
                            contradiction=knowledge_ask.CONTRADICTION),
                        f"card {ticket.id}: {ticket.title}")
                except Exception as exc:  # noqa: BLE001 — a role that is away is a question for the person
                    log.warning("BEEVERFORGE_ASK_PO_AWAY: the product role could not answer on "
                                "#%s (%s)", bare, str(exc)[:120])
                    answer = None
                if record is None:
                    record = role.entries()
                judged = knowledge_ask.judge(
                    getattr(answer, "text", "") if answer is not None
                    and getattr(answer, "ok", False) else "", record)
                outcome = (knowledge_ask.PO_ANSWERED if judged.accepted else
                           knowledge_ask.PO_CONTRADICTORY if judged.outcome ==
                           knowledge_ask.CONTRADICTORY else knowledge_ask.PO_COULD_NOT)
                rounds += _counted_round(bare, qhash, outcome, key=key, trigger=trigger,
                                         question=question, ts=now())
                (settled if judged.accepted else to_person).append((question, judged))
    except Exception as exc:  # noqa: BLE001 — the ask informs; the caller does what it did before
        log.warning("BEEVERFORGE_ASK_FAILED: asking the record about #%s failed (%s)", bare,
                    str(exc)[:160], exc_info=True)
        return Asked(degraded=f"ask: {str(exc)[:160]}")

    degraded = ""
    if rounds:
        try:
            # the rounds an earlier write lost go with these: the ledger folds a row it has twice
            if write(project.name, pending + rounds) < len(pending) + len(rounds):
                raise RuntimeError("the ledger did not take every round")
            _UNCOUNTED.pop(project.name, None)
        except Exception as exc:  # noqa: BLE001 — uncounted rounds are said: the bound can reset
            _UNCOUNTED[project.name] = (pending + rounds)[-UNCOUNTED_ROWS:]
            if len(pending) + len(rounds) > UNCOUNTED_ROWS:
                log.warning("only the newest %d uncounted rounds are kept (UNCOUNTED_ROWS): %d "
                            "are dropped", UNCOUNTED_ROWS,
                            len(pending) + len(rounds) - UNCOUNTED_ROWS)
            degraded = f"ledger: {str(exc)[:120]}"
            log.warning("BEEVERFORGE_ASK_ROUND_UNCOUNTED: the rounds on #%s could not be recorded "
                        "(%s) — kept in this process, so they are not asked again before a "
                        "restart", bare, str(exc)[:120])

    facts = "\n".join(f"- {_facts(q, j, lang)}" for q, j in settled)
    if settled:
        degraded = _write_what_the_record_settled(tracker, ticket, settled, lang) or degraded

    if not to_person:
        if not park:
            # A CARD IN THE BACKLOG IS NOT PARKED, and what the record settles never queues it:
            # `_requeued` parks the card and answers it back to TO-DO, past the Tech Lead's check.
            if settled:
                try:
                    say(ticket.id, tl_voice.say(tl_voice.NARRATION, "gather.established", lang,
                                                facts=facts))
                except Exception:  # noqa: BLE001 — the card's body carries it too
                    log.warning("BEEVERFORGE_ASK_UNSAID: could not comment what the record "
                                "settled on #%s", bare)
            return Asked(ANSWERED, answered=len(settled), degraded=degraded,
                         note=tl_voice.say(tl_voice.NARRATION, "ask.nothing-asked", lang,
                                           answered=len(settled), asked=0))
        return _requeued(project, tracker, ticket, lang, facts, settled, degraded, event_id)

    if settled:
        try:
            say(ticket.id, tl_voice.say(tl_voice.NARRATION, "gather.established", lang,
                                        facts=facts))
        except Exception:  # noqa: BLE001 — commentary is cosmetic, and the log says what was lost
            log.warning("BEEVERFORGE_ASK_UNSAID: could not comment what the record settled on #%s",
                        bare)

    people = [str(x).strip() for x in asked_of if str(x).strip()]
    requester = people[0] if people else tracker_requester_of(ticket)
    bullets: list[str] = []
    for question, judged in to_person:
        bullets.append(f"- {question}")
        if (judged is not None and judged.outcome == knowledge_ask.CONTRADICTORY
                and judged.citations):
            bullets.append("- " + tl_voice.say(
                tl_voice.NARRATION, "ask.contradiction", lang,
                quotes="; ".join(f'"{c.quote}" ({_where(c, lang)})' for c in judged.citations)))
    qs_text = "\n".join(bullets)
    if not requester:
        try:
            say(ticket.id, tl_voice.say(tl_voice.NARRATION, "ask.unaddressed", lang,
                                        questions=qs_text))
        except Exception:  # noqa: BLE001
            log.warning("BEEVERFORGE_ASK_UNSAID: could not comment the questions on #%s", bare)
        return Asked(NOBODY, answered=len(settled), asked=len(to_person),
                     note="the card names nobody this tracker can notify", degraded=degraded)

    qhash = g.question_hash([q for q, _ in to_person])
    try:
        if any(x.subject == bare and x.about == qhash
               for x in waiting(read(project.name), kind=CARD_QUESTION)):
            return Asked(ASKED, answered=len(settled), asked=len(to_person),
                         note="the same question is already on the card and waiting")
    except Exception:  # noqa: BLE001 — an unreadable ledger must not stop the question
        log.warning("BEEVERFORGE_ASK_NO_LEDGER: could not read the ledger for an earlier copy of "
                    "the question on #%s", bare, exc_info=True)
    asked_at = now()
    found = _what_was_found(to_person, lang)
    if not park:
        return _asked_of_a_card_in_the_backlog(
            project, tracker, ticket, to_person, qs_text, qhash, found, say=say, lang=lang,
            requester=requester, asked_at=asked_at, trigger=trigger, group=group or "gate",
            answered=len(settled), degraded=degraded,
            mention=", ".join(_mention(tracker, who) for who in people) if people else "",
            proposed=proposed)
    moved = transition(
        project, ticket.id, CardEvent.QUESTION_ASKED, by="the workflow",
        why=" / ".join(q for q, _ in to_person)[:280],
        facts={"note": tl_voice.say(tl_voice.NARRATION, "ask.asked", lang,
                                    mention=_mention(tracker, requester), questions=qs_text,
                                    marker=g.marker_for(qhash)),
               "about": qhash,
               "asked": {"requester": requester, "poster": poster, "asked_at": asked_at,
                         "paths": "", "question": " / ".join(q for q, _ in to_person)[:800],
                         "gap_keys": "", "repo": repo, "language": lang,
                         knowledge_ask.CTX_TRIGGER: trigger,
                         knowledge_ask.CTX_REQUIREMENT: str(requirement or "")}},
        tracker=tracker, event_id=event_id("question_asked"))
    if moved.refused:
        return Asked(answered=len(settled), asked=len(to_person), note="the card's door refused",
                     degraded=f"door: {moved.refused[:160]}")
    said, parked = moved.outcome("comment"), moved.outcome("column")
    if said.startswith("failed") or parked.startswith("failed"):
        return Asked(answered=len(settled), asked=len(to_person), note="the question did not land",
                     degraded=f"door: comment {said[:80]} / park {parked[:80]}")
    _open_the_conversation(project, ticket, to_person, found, trigger=trigger,
                           group=group or "now", requester=requester, marker=qhash, lang=lang,
                           asked_at=asked_at, proposed=proposed)
    return Asked(ASKED, answered=len(settled), asked=len(to_person), degraded=degraded,
                 note=tl_voice.say(tl_voice.NARRATION, "ask.nothing-asked", lang,
                                   answered=len(settled), asked=len(to_person)))


def _waits_for_acceptance(ticket) -> bool:
    """Whether `ticket` is held for a person's acceptance of verifying it by hand. A card that
    cannot be read that way is not."""
    from beeverforge.product import readiness

    try:
        return bool(readiness.awaits_acceptance(ticket))
    except Exception as exc:  # noqa: BLE001 — not read as held; the record answers as it did
        log.info("could not read whether #%s waits for an acceptance (%s)",
                 getattr(ticket, "id", "?"), str(exc)[:120])
        return False


def _what_was_found(to_person, lang: str) -> str:
    """What the PO found in the record for the questions it could not settle, as one sentence — the
    passages a contradictory record holds, or that nothing recorded settles it."""
    from beeverforge.techlead import voice as tl_voice

    quotes = [f'"{c.quote}" ({_where(c, lang)})' for _q, judged in to_person
              if judged is not None for c in (judged.citations or ())]
    if not quotes:
        return tl_voice.say(tl_voice.NARRATION, "action.seed.found-nothing", lang)
    return tl_voice.say(tl_voice.NARRATION, "action.seed.found-quotes", lang,
                        quotes="; ".join(quotes[:4]))


def _open_the_conversation(project, ticket, to_person, found: str, *, trigger: str, group: str,
                           requester: str, marker: str, lang: str, asked_at: str,
                           proposed: str = "") -> str:
    """The needs-action conversation bound to the question, opened beside the card's comment —
    best-effort and said: the comment stands where the conversation could not be opened."""
    try:
        from beeverforge.product import action_sessions

        return action_sessions.open_session(
            project, ticket=ticket, to_person=[q for q, _ in to_person], found=found,
            trigger=trigger, group=group, requester=requester, marker=marker, language=lang,
            asked_at=asked_at, **({"proposed": proposed} if proposed else {}))
    except Exception as exc:  # noqa: BLE001 — the card's comment is the path that stands
        log.warning("BEEVERFORGE_ASK_NO_CONVERSATION: could not open the needs-action "
                    "conversation for #%s (%s) — the question is on the card only",
                    getattr(ticket, "id", "?"), str(exc)[:160])
        return ""


def _asked_of_a_card_in_the_backlog(project, tracker, ticket, to_person, qs_text: str, qhash: str,
                                    found: str, *, say, lang: str, requester: str, asked_at: str,
                                    trigger: str, group: str, answered: int,
                                    degraded: str, mention: str = "",
                                    proposed: str = "") -> Asked:
    """A question about a card still in Backlog: the comment on the card and the conversation, and
    NOTHING parked — the card is not in the factory's hands, and an answer to it must never put it
    in the queue by itself (only the Tech Lead's own check queues a card)."""
    from beeverforge.product import action_sessions
    from beeverforge.techlead import voice as tl_voice

    # THE SAME QUESTION IS POSTED ON THE CARD ONCE: a repeat of the marker reopens nothing in the
    # conversation (`open_session`), and it must not comment again either
    try:
        again = action_sessions.find(action_sessions._product(project), card=str(ticket.id))
    except Exception as exc:  # noqa: BLE001 — an unreadable registry posts, as it did
        log.warning("BEEVERFORGE_NEEDS_ACTION_UNREAD: could not look for an earlier copy of the "
                    "question on #%s (%s) — it is posted", ticket.id, str(exc)[:120])
        again = None
    repeat = (again is not None and again.about.get("marker") == qhash
              and not again.about.get("settled_at"))
    try:
        if not repeat:
            say(ticket.id, tl_voice.say(tl_voice.NARRATION, "ask.asked-merge"
                                        if trigger == AT_THE_MERGE else "ask.asked-gate", lang,
                                        mention=mention or _mention(tracker, requester),
                                        questions=qs_text, marker=g.marker_for(qhash)))
    except Exception as exc:  # noqa: BLE001 — the conversation is the path that stands
        log.warning("BEEVERFORGE_ASK_UNSAID: could not comment the question on #%s (%s)",
                    ticket.id, str(exc)[:120])
        degraded = degraded or f"comment: {str(exc)[:120]}"
    thread = _open_the_conversation(project, ticket, to_person, found, trigger=trigger,
                                    group=group, requester=requester, marker=qhash, lang=lang,
                                    asked_at=asked_at, proposed=proposed)
    if not thread:
        return Asked(answered=answered, asked=len(to_person), note="the question did not land",
                     degraded=degraded or "conversation: not opened")
    return Asked(ASKED, answered=answered, asked=len(to_person), degraded=degraded,
                 note=tl_voice.say(tl_voice.NARRATION, "ask.nothing-asked", lang,
                                   answered=answered, asked=len(to_person)))


def ask_in_the_backlog(project, tracker, ticket, questions: list[str], *, trigger: str,
                       lang: str, now: Callable[[], str], comment: Callable | None = None,
                       found: str = "", asked_of: tuple[str, ...] = ()) -> Asked:
    """Put `questions` about `ticket` to its requester AS A QUESTION ABOUT A CARD IN THE BACKLOG:
    the comment on the card and the needs-action conversation (group `gate`), and NOTHING parked
    (ready-before-the-lane: no Needs Action before a job exists). For a caller that already asked
    the product role and holds what it could not settle (the gather): the role is not asked again.
    `asked_of` puts it to those people instead, as `ask_first` does: whoever made a decision is the
    one who can say what it meant. NEVER RAISES."""
    from beeverforge.contracts.ticket import tracker_requester_of

    wanted = [" ".join(str(q).split()) for q in questions if str(q).strip()][:g.QUESTIONS_PER_CARD]
    if not wanted:
        return Asked(note="nothing to ask")
    try:
        people = [str(x).strip() for x in asked_of if str(x).strip()]
        requester = people[0] if people else tracker_requester_of(ticket)
        to_person = [(q, None) for q in wanted]
        if not requester:
            (comment or tracker.comment)(ticket.id, _voice("ask.unaddressed", lang,
                                                           questions="\n".join(
                                                               f"- {q}" for q in wanted)))
            return Asked(NOBODY, asked=len(wanted),
                         note="the card names nobody this tracker can notify")
        qhash = g.question_hash(wanted)
        return _asked_of_a_card_in_the_backlog(
            project, tracker, ticket, to_person, "\n".join(f"- {q}" for q in wanted), qhash,
            found or _what_was_found(to_person, lang), say=comment or tracker.comment, lang=lang,
            requester=requester, asked_at=now(), trigger=trigger, group="gate", answered=0,
            degraded="", mention=", ".join(_mention(tracker, who) for who in people))
    except Exception as exc:  # noqa: BLE001 — the caller still routes the card; the log says this
        log.warning("BEEVERFORGE_ASK_FAILED: asking about #%s in the backlog failed (%s)",
                    getattr(ticket, "id", "?"), str(exc)[:160])
        return Asked(degraded=f"ask: {str(exc)[:160]}")


def _counted_round(card: str, qhash: str, outcome: str, *, key: str, trigger: str, question: str,
                   ts: str) -> list:
    """The ledger rows of one question's round with the product role: opened and closed with its
    outcome in one breath, so nothing waits on it and the bounds count it (`PO_ROUND`)."""
    from beeverforge.memory.ledger import PO_ROUND, close_by_observation, open_loop

    opened = open_loop(
        PO_ROUND, card, owner="techlead", about=qhash, ts=ts,
        context={knowledge_ask.CTX_REQUIREMENT: key, knowledge_ask.CTX_PO_ROUND: "1",
                 knowledge_ask.CTX_TRIGGER: trigger, "question": question[:400]})
    return close_by_observation([opened], {(PO_ROUND, card, qhash): outcome})


def _write_what_the_record_settled(tracker, ticket, settled, lang: str) -> str:
    """What the record answered, as quoted lines on the card's own body — where the builder and
    readiness read it, as the sweep writes the person's answer. Best-effort: the comment carries
    it too. Returns what degraded, `""` when nothing did."""
    from beeverforge.techlead import voice as tl_voice

    bare = str(ticket.id).strip().lstrip("#")
    try:
        body = knowledge_ask.with_section(
            getattr(ticket, "raw", "") or "",
            tl_voice.say(tl_voice.NARRATION, "ask.card-heading.record", lang),
            [_facts(q, j, lang) for q, j in settled])
        if body != (getattr(ticket, "raw", "") or ""):
            from beeverforge.product import card_text

            card_text.write(tracker, ticket.id, getattr(ticket, "raw", "") or "", body)
        return ""
    except Exception as exc:  # noqa: BLE001 — the comment still carries it
        log.warning("BEEVERFORGE_ASK_CARD_NOT_WRITTEN: could not write the record's answer on "
                    "#%s (%s) — it is commented, and the card may be asked about it again",
                    bare, str(exc)[:120])
        return f"card: {str(exc)[:120]}"


def _mention(tracker, requester: str) -> str:
    fn = TRACKER.ask(tracker, "mention")
    who = (requester or "").strip()
    if not fn or not who:
        return who
    try:
        return fn(who) or who
    except Exception as exc:  # noqa: BLE001 — an unrenderable mention must not cost the question
        log.info("could not render a mention for %s (%s) — using the plain name", who, exc)
        return who


def _requeued(project, tracker, ticket, lang: str, facts: str, settled, degraded: str,
              event_id) -> Asked:
    """Everything was settled by the record: the card carries it and goes back to TO-DO — through
    the door, which parks it first (a card the factory is working is not a parked card, and the
    answer's return is defined from the park) and returns it with the one comment."""
    from beeverforge.contracts import JobState
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.techlead import voice as tl_voice

    note = tl_voice.say(tl_voice.NARRATION, "ask.answered-by-record", lang, facts=facts)
    try:
        parked = transition(project, ticket.id, CardEvent.PARKED, by="the workflow",
                            facts={"job_state": JobState.NEEDS_REFINEMENT.value, "note": ""},
                            tracker=tracker, event_id=event_id("parked"))
        back = None if parked.refused else transition(
            project, ticket.id, CardEvent.QUESTION_ANSWERED, by="the workflow",
            facts={"note": note, "about": ""}, tracker=tracker,
            event_id=event_id("question_answered"))
    except Exception as exc:  # noqa: BLE001 — the answer is on the card; the move is said
        log.warning("BEEVERFORGE_ASK_NOT_REQUEUED: could not return #%s to the queue (%s)",
                    ticket.id, str(exc)[:120])
        return Asked(answered=len(settled), degraded=degraded or f"requeue: {str(exc)[:120]}",
                     note="settled by the record; the card could not be returned")
    refused = parked.refused or (back.refused if back is not None else "")
    if refused:
        log.warning("BEEVERFORGE_ASK_NOT_REQUEUED: the card's door refused #%s (%s)", ticket.id,
                    refused[:120])
        try:
            tracker.comment(ticket.id, note)
        except Exception:  # noqa: BLE001
            log.warning("BEEVERFORGE_ASK_UNSAID: could not comment what the record settled on #%s",
                        ticket.id)
        return Asked(answered=len(settled), degraded=degraded or f"door: {refused[:120]}",
                     note="settled by the record; the card's door refused the move")
    return Asked(ANSWERED, answered=len(settled), degraded=degraded,
                 note=tl_voice.say(tl_voice.NARRATION, "ask.nothing-asked", lang,
                                   answered=len(settled), asked=0))


# ── the person's answer, applied — whether it came on the card or in the conversation ──────────

@dataclass
class Applied:
    """What `apply_answer` did: nothing `refused`, or why the answer could not be applied; and
    the `resume` row when a parked job's resume is due (the caller writes it)."""

    refused: str = ""
    refusal: str = ""
    recorded: bool = False
    resume: object = None


def stamp() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat(timespec="seconds")


def write_the_answer_on_the_card(tracker, ref: str, *, question: str, answer: str, who: str,
                                 lang: str) -> bool:
    """What the requester answered, as a quoted line on the card's own body (S4): where the builder
    reads it, and where readiness finds the quotation it asked for. Best-effort and said when it
    does not land — the answer is on the card as a comment either way."""
    try:
        ticket = tracker.get_ticket(ref)
        body = knowledge_ask.with_section(
            getattr(ticket, "raw", "") or "",
            _voice("ask.card-heading.person", lang, who=who),
            [_voice("ask.card-qa", lang, question=question, answer=answer)])
        if body != (getattr(ticket, "raw", "") or ""):
            from beeverforge.product import card_text

            card_text.write(tracker, ref, getattr(ticket, "raw", "") or "", body)
        return True
    except Exception as exc:  # noqa: BLE001 — the comment holds the answer; the log says what failed
        log.warning("BEEVERFORGE_ASK_CARD_NOT_WRITTEN: could not write the answer on #%s (%s) — "
                    "it stays a comment", ref, str(exc)[:120])
        return False


def _voice(key: str, lang: str, **params) -> str:
    from beeverforge.techlead import voice as tl_voice

    return tl_voice.say(tl_voice.NARRATION, key, lang, **params)


def resume_is_due(ref: str, *, about: str, ts: str, by: str):
    """The row that says a parked job's question was answered and its resume is due (`RESUME_DUE`):
    the tech-lead's round sends it and closes it. A work item for the engine client, not a promise
    about a card, which is why it is its own kind and is opened here and not through the door."""
    from beeverforge.memory.ledger import RESUME_DUE, open_loop

    return open_loop(RESUME_DUE, str(ref).lstrip("#"), owner="techlead", about=about, ts=ts,
                     context={"answered_by": by})


def recorded_on_its_requirement(project, *, about: str, question: str, answer: str, who: str,
                                where: str, requirement: str, lang: str,
                                settles: list[str] | None = None):
    """The answer to a question of the factory's, recorded as a decision on the requirement it is
    about (a fact, when it is about none) — AND THE REQUIREMENT'S OPEN QUESTIONS IT ANSWERS CLOSED
    with it, as for a decision taken in any conversation (2026-12-13). `settles` are the ones the
    caller's own call already named; None asks which (`action_sessions.settles_of`)."""
    from beeverforge.product import action_sessions
    from beeverforge.product.module import ProductModule

    module = ProductModule(project, via="api")
    if not str(requirement).isdigit():
        return module.record_answer(about=about, question=question, answer=answer, said_by=who,
                                    where=where)
    number, ask, spoken = int(requirement), settles is None, {}
    if ask:
        settles, spoken = action_sessions.settles_of(
            project, module, number, f"{' '.join(question.split())} — {answer}", language=lang)
    result = module.record_answer(about=about, question=question, answer=answer, said_by=who,
                                  where=where, requirement=number,
                                  **({"settles": settles} if settles else {}))
    if ask and settles and result.ok:
        action_sessions.after_an_answer(project, module, number, language=lang, spoken=spoken,
                                        by=who)
    return result


def apply_answer(project, tracker, loop, *, answer: str, who: str, lang: str, now: str) -> Applied:
    """What an answer to the Tech Lead's own question does (S4) — ONE function for the sweep, which
    reads the answer on the card, and for the conversation, which takes it from the person's
    confirmation: the answer is recorded as a decision on the requirement (so the role answers it
    alone next time), written on the card, and the card goes back through the door — which closes
    the question — to the queue, and a parked job's resume is made due.

    THE DOOR'S EVENT ID IS THE QUESTION'S, so an answer that arrives both ways is decided once.
    `refused` says why the card could not be returned, and then the question stays open."""
    from beeverforge.lifecycle import CardEvent, transition

    ref, ctx = loop.subject, loop.context or {}
    number = (ctx.get("requirement") or "").strip()
    question = ctx.get("question", "")
    result = recorded_on_its_requirement(
        project, about=" ".join(question.split())[:120], question=question, answer=answer, who=who,
        where=f"card #{ref}", requirement=number, lang=lang)
    recorded = bool(result.ok or result.existed)
    write_the_answer_on_the_card(tracker, ref, question=question, answer=answer, who=who,
                                 lang=lang)
    said = (_voice("gather.answered", lang, who=who, where="product context") if recorded else
            _voice("gather.on-card-only", lang, who=who, why=(result.detail or "")[:160]))
    moved = transition(project, ref, CardEvent.QUESTION_ANSWERED, by=who or "",
                       facts={"note": said, "about": loop.about}, tracker=tracker,
                       event_id=f"question_answered-{ref}-{loop.about}-{loop.ts}")
    if moved.refused:
        log.warning("BEEVERFORGE_ASK_NOT_RETURNED: #%s answered, and its card could not be read "
                    "— left open, tried again (%s)", ref, moved.refused[:160])
        return Applied(refused=moved.refused[:160], recorded=recorded)
    if moved.outcome("column").startswith("failed") and not moved.recorded:
        log.warning("BEEVERFORGE_ASK_NOT_RETURNED: #%s answered but could not be returned to the "
                    "queue, and nothing records it — left for a person", ref)
    resume = (resume_is_due(ref, about=loop.about, ts=now, by=who)
              if ctx.get("trigger", "") == knowledge_ask.REQUIREMENT_PARK else None)
    if resume is not None:
        from beeverforge.memory import store as loop_store

        loop_store.write(project.name, [resume])
    return Applied(recorded=recorded, resume=resume)


def apply_the_answer_on_the_card(project, tracker, ref: str, *, question: str, requirement: str,
                                 answer: str, who: str, lang: str,
                                 settles: list[str] | None = None) -> Applied:
    """The answer to a question about a card that is still in Backlog: the decision recorded and
    the answer written on the card, and NOTHING moved — the Tech Lead's own check decides whether
    the card may be queued, and is asked again."""
    result = recorded_on_its_requirement(
        project, about=" ".join(question.split())[:120], question=question, answer=answer, who=who,
        where=f"card #{ref}" if ref else "the conversation", requirement=requirement, lang=lang,
        settles=settles)
    recorded = bool(result.ok or result.existed)
    on_the_card = (write_the_answer_on_the_card(tracker, ref, question=question, answer=answer,
                                                who=who, lang=lang) if ref else False)
    if not recorded and not on_the_card:
        return Applied(refused=(result.detail or "the answer could not be written")[:160],
                       refusal=str(getattr(result, "refusal", "") or ""))
    return Applied(recorded=recorded)
