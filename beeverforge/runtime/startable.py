"""Whether a card can start now, and why not — ONE answer, for every surface that says "ready".

WHAT HAPPENED. "Ready" meant three things. The queue's proposal called a card ready when its text
stated something testable (`queue.readiness`); the product owner's `board.md` and the board page
when the start check, run again on its text, found nothing against it (`sight.checked`); the
queue's numbers when nothing it waits for was still open (`pickup_order.places`). None of them read
what the factory had RECORDED about the card. So a selection said in words listed four cards the
board itself called not ready, two of them refused by the start check minutes before for a
question their text leaves open, and they were refused again only after the person's yes; and the
product owner, asked what still needed an approval, read eighteen cards as ready to approve, five
of which could not start at all.

THE ANSWER (`judge`), from the board read and the card's record, each reason with its kind and its
sentence:

    waits         it waits for cards not delivered yet — it may go in the queue, and it starts by
                  itself once they are
    wait_unread   a wait written on it names no card: which card it means is settled first
    circle        it is in a circle of waits, or behind one
    front         it waits for a part of its breakdown that has no card yet
    refinement    it is awaiting refinement with the product owner (`runtime/endings.py`)
    refused       the start check refused it (`runtime/ready`); asked for again once what the
                  check read has changed, it goes in the queue and is checked there (`asked_for`)
    question      …and what the check refused is a question its text leaves open
    asked         a question about it waits for a person's answer in a conversation
    vague         nothing testable is written on it (the parser's reading, `triage.has_criteria`)
    a_person      a person holds it, or it only groups other cards
    repository    its change is in a repository no job of this board works: one the product does not
                  declare, or another than the project's own on a board that keeps every card in one
                  place (`card_repo.not_run_here`, the question every start door asks)
    not_ready     the start check, asked now with the project's gates, finds it cannot start

ONLY `waits` LETS A CARD INTO THE QUEUE (`Startable.queueable`): it starts by itself once what it
waits for is delivered, and a person who approves it approves that. Every other reason holds it
(`Startable.holds`): a proposal lists it apart, with the reason, before the yes; `board.md` and the
board page call it not ready, with the reason; and in the queue a card the start doors will turn
away (`TURNED_AWAY`: awaiting refinement, refused and unchanged, of a repository no job here works)
has no number.

WHAT COULD NOT BE READ IS SAID AS THAT. A record that could not be read is `unknown`, never "no
reason": a reader says the card is not known to start, never that it starts.

SAID FROM ITS KIND, IN THE READER'S LANGUAGE. A reason is the platform's sentence for its kind and
date; what the record says in free words (the builder's reason, the check's sentence, its question)
is quoted only when its words say it is the reader's language (`voice._in_their_language`), what
the check recorded as data is said in theirs, and the rest is said to be written on the card. Seen
on a test product: "#28 está na fila ainda sem número: awaiting refinement with the product owner
since 2026-12-14: “It cannot start yet…”" — the queue's reason was computed once, in the operators'
English, and every reader filled its own sentence with it. So a reason travels with the queue as
what it was said FROM (`Turned`, `Why.data`), and every reader says it again in its reader's
language (`said_again`). With no reader's language (the operators' and the role's English) a
record's words are quoted as they were.

`read` asks the stores once for many cards (the record, the recorded verdicts, the open
conversations); `reading` builds the same from facts a caller already holds, so a pure renderer
(`board_view.compose`) asks the same function the others do.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from beeverforge.contracts.refs import canonical_ref, ref_label

log = logging.getLogger("beeverforge.startable")

WAITS, WAIT_UNREAD, CIRCLE, FRONT = "waits", "wait_unread", "circle", "front"
REFINEMENT, REFUSED, QUESTION, ASKED = "refinement", "refused", "question", "asked"
VAGUE, A_PERSON, NOT_READY = "vague", "a_person", "not_ready"
REPOSITORY = "repository"
KINDS = (REPOSITORY, REFINEMENT, REFUSED, QUESTION, ASKED, CIRCLE, FRONT, WAIT_UNREAD, WAITS, VAGUE,
         A_PERSON, NOT_READY)
#: The reasons a start door turns a card away whichever column it is in — so a queued card held
#: for one has no number in the queue: it will not start as it is.
TURNED_AWAY = frozenset({REFINEMENT, REFUSED, QUESTION, REPOSITORY})
#: The reasons read off a card's text by the platform's parser, not by the start check: they hold
#: a card the platform SELECTS, never one a person names (the start check decides those).
GUESSED = frozenset({VAGUE, A_PERSON})

#: What is said, per language: the reasons whose sentence is this module's own.
_SAID = {
    "en": {
        "waits": "it waits for {deps}, not delivered yet",
        "words": ("what it waits for is written on it in words that name no card ({words}), and it "
                  "does not start before somebody says which card they mean"),
        "refused": "the start check refused it on {date}: {why}",
        "refused.again": (". Once its text, the main line, its documents or what was said on it "
                          "changes, that refusal no longer stands"),
        "question": ("its text leaves a question open, which the start check asked on {date}: "
                     "{question}"),
        "asked": "a question about it waits for an answer in its conversation",
        "vague": "nothing testable is written on it yet",
        "earlier_text": ("it was written from an earlier text of {requirement}, and waits to be "
                         "written again"),
        "a_person": "a person holds it, or it only groups other cards",
        "unknown": "what the factory recorded about it could not be read just now",
        "refinement": "awaiting refinement with the product owner since {date}",
        "question.bare": ("its text leaves a question open, which the start check asked on {date} "
                          "and wrote on the card"),
        "on_the_card": "what it still lacks is written on the card",
        "as_it_is": "it will not start as it is",
        "undeclared": ("its change is in the code of `{home}`, which is not one of this product's "
                       "repositories{declared}"),
        "one_place": ("its change is in the code of `{home}`, and this board starts only the cards "
                      "of its own repository"),
    },
    "pt-BR": {
        "waits": "espera por {deps}, ainda não entregue",
        "words": ("o que ele espera está escrito em palavras que não citam nenhum cartão "
                  "({words}), e ele não começa antes de alguém dizer qual cartão é"),
        "refused": "a checagem de início recusou o cartão em {date}: {why}",
        "refused.again": (". Quando mudar o texto dele, a linha principal, os documentos dele ou "
                          "o que foi dito nele, essa recusa deixa de valer"),
        "question": ("o texto deixa uma pergunta em aberto, que a checagem de início fez em "
                     "{date}: {question}"),
        "asked": "uma pergunta sobre ele espera resposta na conversa dele",
        "vague": "ainda não há nada escrito ali que se possa testar",
        "earlier_text": ("foi escrito a partir de um texto anterior do {requirement}, e espera "
                         "ser escrito de novo"),
        "a_person": "uma pessoa cuida dele, ou ele só agrupa outros cartões",
        "unknown": "não deu para ler agora o que a fábrica registrou sobre ele",
        "refinement": "aguardando refinamento com o PO desde {date}",
        "question.bare": ("o texto deixa uma pergunta em aberto, que a checagem de início fez em "
                          "{date} e escreveu no cartão"),
        "on_the_card": "o que ainda falta está escrito no cartão",
        "as_it_is": "ele não começa como está",
        "undeclared": ("a mudança dele é no código de `{home}`, que não está entre os repositórios "
                       "deste produto{declared}"),
        "one_place": ("a mudança dele é no código de `{home}`, e este quadro só começa os cartões "
                      "do próprio repositório"),
    },
}


def _say(key: str, language, **params) -> str:
    from beeverforge.product.voice import _pick

    return _pick(_SAID, language)[key].format(**params)


@dataclass(frozen=True)
class Why:
    """One reason a card does not start now: its kind (`KINDS`), its sentence, and the cards it
    names (what it waits for)."""

    kind: str
    said: str
    cards: tuple[str, ...] = ()
    #: WHAT IT WAS SAID FROM, so it is said again in another language (`said_in`): the date it was
    #: recorded, the record's free words as written, what the start check recorded as missing
    #: (`contract.Missing` as data) and the builder's finding part by part
    date: str = ""
    quoted: str = ""
    #: — or, of a repository no job here works (`REPOSITORY`, `quoted` its name), why, and what
    #: the product declares
    missing: tuple = ()
    finding: dict | None = field(default=None, compare=False)

    def data(self) -> dict:
        """As plain data, for a reading that is kept (the product owner's board read)."""
        return {"kind": self.kind, "said": self.said, "cards": list(self.cards),
                "date": self.date, "quoted": self.quoted, "missing": list(self.missing),
                "finding": self.finding}

    @classmethod
    def of(cls, raw: Mapping) -> Why:
        """A `Why` back from `data`."""
        return cls(kind=str(raw.get("kind") or ""), said=str(raw.get("said") or ""),
                   cards=tuple(raw.get("cards") or ()), date=str(raw.get("date") or ""),
                   quoted=str(raw.get("quoted") or ""), missing=tuple(raw.get("missing") or ()),
                   finding=raw.get("finding") if isinstance(raw.get("finding"), dict) else None)


class Turned(str):
    """Why a start door turns a card away as it is: the sentence the operators read (the value),
    and the reasons it was said from (`whys`), which every reader says again in its own reader's
    language (`said_in`)."""

    whys: tuple[Why, ...]

    def __new__(cls, whys: Iterable[Why]) -> Turned:
        whys = tuple(whys)
        made = super().__new__(cls, "; ".join(w.said for w in whys))
        made.whys = whys
        return made

    def said_in(self, language) -> str:
        return "; ".join(said_in(w, language) for w in self.whys)

    def data(self) -> list[dict]:
        return [w.data() for w in self.whys]

    @classmethod
    def of(cls, raw: Iterable[Mapping]) -> Turned:
        return cls(Why.of(w) for w in raw or () if isinstance(w, Mapping))


@dataclass(frozen=True)
class Startable:
    """Whether `ref` can start now: `whys` every reason it does not, `unknown` what of it could not
    be read."""

    ref: str
    whys: tuple[Why, ...] = ()
    unknown: tuple[str, ...] = ()

    @property
    def holds(self) -> tuple[Why, ...]:
        """The reasons that keep it out of the queue — every one but a wait for a card."""
        return tuple(w for w in self.whys if w.kind != WAITS)

    @property
    def queueable(self) -> bool:
        """Whether it may go in the queue: nothing holds it but what it waits for."""
        return not self.holds

    @property
    def can(self) -> bool:
        """Whether it starts the moment the factory reaches it."""
        return not self.whys and not self.unknown

    @property
    def turned_away(self) -> tuple[Why, ...]:
        """The reasons a start door turns it away, in any column (`TURNED_AWAY`)."""
        return tuple(w for w in self.whys if w.kind in TURNED_AWAY)

    def said(self, kinds: Iterable[str] | None = None) -> str:
        """Its reasons in one clause — of `kinds` when given, else every one that holds it, else
        every one."""
        chosen = (tuple(w for w in self.whys if w.kind in set(kinds)) if kinds is not None
                  else self.holds or self.whys)
        return "; ".join(w.said for w in chosen)

    def facts(self) -> dict:
        """As data, for a reader that draws it."""
        return {"can": self.can, "queueable": self.queueable, "unknown": list(self.unknown),
                "why": [{"kind": w.kind, "said": w.said, "cards": list(w.cards)}
                        for w in self.whys]}


@dataclass
class Reading:
    """What `judge` reads, for every card asked at once. `awaiting`, `refusals` and `questions` are
    None when they could not be read; `checked` is the start check's conclusive verdicts (None for
    a card it clears), or None when it was not asked. `repositories` is why a card's repository is
    not worked from this board (`card_repo.NotRunHere`)."""

    cards: dict = field(default_factory=dict)
    waits: dict = field(default_factory=dict)
    circles: dict = field(default_factory=dict)
    fronts: dict = field(default_factory=dict)
    vague: set = field(default_factory=set)
    persons: set = field(default_factory=set)
    awaiting: dict | None = field(default_factory=dict)
    refusals: dict | None = field(default_factory=dict)
    questions: dict | None = field(default_factory=dict)
    checked: dict | None = None
    repositories: dict = field(default_factory=dict)


#: "Read it from the store" — the default of `read`'s record arguments.
_READ = object()


def _keyed(found: Mapping | None) -> dict | None:
    return None if found is None else {canonical_ref(k): v for k, v in found.items()}


def reading(project, tickets, refs, *, stages=None, checked=None, decided=None,
            awaiting=None, refusals=None, questions=None, repositories=None) -> Reading:
    """`Reading` for `refs` out of the board read `tickets` (`triage.Ticket`s) and the facts the
    caller hands: `awaiting` (`{ref: endings.Ending}`), `refusals` (`{ref: ready.Verdict}`),
    `questions` (`{ref: conversation}`), each None when it could not be read, and `repositories`
    (`repositories_of`). Reads nothing.
    NEVER RAISES: a part of the board that could not be read is left out, and said in the log."""
    from beeverforge.product.queue import readiness, waiting
    from beeverforge.runtime import circles
    from beeverforge.techlead import sight

    tickets = list(tickets or ())
    asked = [canonical_ref(r) for r in refs or () if canonical_ref(r)]
    by_ref = {canonical_ref(t.number): t for t in tickets}
    out = Reading(awaiting=_keyed(awaiting), refusals=_keyed(refusals),
                  questions=_keyed(questions), checked=_keyed(checked),
                  repositories=_keyed(repositories) or {})
    try:
        parse = sight._from_the_board(project, tickets)
        for ref in asked:
            if ref in by_ref:
                out.cards[ref] = parse(str(by_ref[ref].number))
    except Exception as exc:  # noqa: BLE001 — a card not parsed is judged without its record
        log.info("BEEVERFORGE_STARTABLE_UNREAD the cards could not be parsed (%s)", str(exc)[:160])
    try:
        found = sight.still_waits(project, tickets, [str(by_ref[r].number) for r in asked
                                                     if r in by_ref], decided=decided)
        out.waits = {canonical_ref(k): v for k, v in found.items()}
    except Exception as exc:  # noqa: BLE001 — what it waits for is then not said
        log.info("BEEVERFORGE_STARTABLE_UNREAD what the cards wait for (%s)", str(exc)[:160])
    try:
        repo = circles.repo_of(project)
    except Exception as exc:  # noqa: BLE001 — a project with no repository keys its cards bare
        log.debug("the project's repository could not be read (%s): its cards are keyed bare",
                  str(exc)[:160])
        repo = ""
    graph = circles.of_the_board(tickets, default_repo=repo)
    labels = {circles.key(t.number, repo): ref_label(t.number) for t in tickets}
    for ref in asked:
        circle = circles.ahead_of(graph, circles.key(ref, repo))
        if circle:
            out.circles[ref] = [labels.get(k, k) for k in circle]
    try:
        out.fronts = {canonical_ref(k): v for k, v in
                      waiting([by_ref[r] for r in asked if r in by_ref], tickets).items()}
    except Exception as exc:  # noqa: BLE001 — what is not filed is then not said
        log.info("BEEVERFORGE_STARTABLE_UNREAD the parts not filed (%s)", str(exc)[:160])
    try:
        state = readiness(tickets, stages=stages)
        out.vague = {canonical_ref(r) for r in state.needs_refinement}
        out.persons = {canonical_ref(r) for r in state.parked}
    except Exception as exc:  # noqa: BLE001 — a board read of another shape says none of these
        log.info("BEEVERFORGE_STARTABLE_UNREAD what the cards' text says (%s)", str(exc)[:160])
    return out


def read(project, tickets, refs, *, stages=None, checked=None, decided=None, awaiting=_READ,
         refusals=_READ, questions=_READ, asked_for=False) -> Reading:
    """`reading`, with what the caller did not hand read from the stores ONCE for every card: the
    cards' record (awaiting refinement), the start check's recorded verdicts and the open
    conversations. `asked_for`: somebody asks for these very cards to start, and a refusal of one
    is compared with what a run would have now (`_still_refused`). A page that only shows a card
    never asks that: it costs a look at the code repository. NEVER RAISES."""
    pre = reading(project, tickets, refs, stages=stages, checked=checked, decided=decided)
    pre.awaiting = (_keyed(awaiting) if awaiting is not _READ
                    else _awaiting_of(project, pre.cards))
    pre.refusals = (_keyed(refusals) if refusals is not _READ
                    else _refusals_of(project, list(pre.cards)))
    if asked_for:
        pre.refusals = _still_refused(project, pre)
    pre.questions = (_keyed(questions) if questions is not _READ else _questions_of(project))
    pre.repositories = repositories_of(project, pre.cards)
    return pre


def repositories_of(project, cards: Mapping[str, object]) -> dict:
    """`{ref: card_repo.NotRunHere}` for each of `cards` (`{ref: contract Ticket}`) whose change is
    in a repository no job of this board works — BY THE QUESTION EVERY START DOOR ASKS
    (`card_repo.not_run_here`), so what is said ready is what starts. Asked once per repository.
    NEVER RAISES: one that could not be asked is left out, and said in the log."""
    from beeverforge.runtime import card_repo

    answers: dict[str, object] = {}
    out = {}
    for ref, card in cards.items():
        home = str(getattr(card, "belongs_to", "") or "")
        if not home:
            continue
        try:
            if home not in answers:
                answers[home] = card_repo.not_run_here(project, home)
        except Exception as exc:  # noqa: BLE001 — the door asks it again at the start
            log.warning("BEEVERFORGE_STARTABLE_UNREAD %s — whether a card of %s runs from this "
                        "board could not be asked (%s)", getattr(project, "name", "?"), home,
                        str(exc)[:160])
            answers[home] = None
        if answers[home] is not None:
            out[canonical_ref(ref)] = answers[home]
    return out


def not_worked_here(project, tickets, refs, *, language=None) -> dict[str, str]:
    """`{ref: why}` for each of `refs`, out of the board read `tickets`, whose change is in a
    repository no job of this board works — for a door that asks nothing else of a card before it
    puts a question to a person. One that could not be asked is not in it: the queue asks it
    again."""
    from beeverforge.runtime import card_repo
    from beeverforge.techlead import sight

    parse = sight._from_the_board(project, list(tickets or ()))
    cards = {}
    for ref in refs:
        try:
            cards[str(ref)] = parse(str(ref))
        except Exception as exc:  # noqa: BLE001 — the queue reads the card again
            log.info("BEEVERFORGE_STARTABLE_UNREAD %s (%s)", ref, str(exc)[:120])
    return {ref: _repository_said(held.home, (held.kind, *held.declared), language)
            for ref, held in repositories_of(project, cards).items()
            if held.kind != card_repo.UNREAD}


def _awaiting_of(project, cards: dict) -> dict | None:
    from beeverforge.runtime import endings

    try:
        return _keyed(endings.awaiting_in(project, dict(cards)))
    except endings.Unreadable as exc:
        log.warning("BEEVERFORGE_STARTABLE_UNREAD %s — the cards' record could not be read (%s)",
                    getattr(project, "name", "?"), exc)
        return None


def _refusals_of(project, refs: list[str]) -> dict | None:
    from beeverforge.runtime import ready

    return _keyed(ready.newest_of(project, refs))


def _still_refused(project, reading_: Reading) -> dict | None:
    """The recorded refusals without those the start door itself would not hold a card for any more:
    the code, the product's documents or what was said on the card moved since (`Verdict.valid_for`,
    THE PICKUP'S OWN RULE). The queue's door compared the card's text alone, so a card refused for
    code that had reached the main line since was refused to whoever asked for it, for ever. What
    could not be read is not a move: the refusal stands."""
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.runtime import endings, ready

    if reading_.refusals is None:
        return None
    out = {}
    for ref, verdict in reading_.refusals.items():
        card = reading_.cards.get(ref)
        try:
            if _refused(reading_, ref) is not None and not _by_hand_unaccepted(verdict, card):
                now = ready.commits_now(project, card)
                if now is not None and not verdict.valid_for(
                        verdict.digest, now["code"], now["context"], ready.spoken(
                            endings.instruction_for(project, ref,
                                                    tracker=build_tracker(project)))):
                    log.info("BEEVERFORGE_STARTABLE_MOVED %s %s — refused on %s, and what the "
                             "check read has changed since: it is checked again in the queue",
                             getattr(project, "name", "?"), ref, verdict.at[:10])
                    continue
        except Exception as exc:  # noqa: BLE001 — not known is not a move
            log.warning("BEEVERFORGE_STARTABLE_UNREAD %s %s — whether what its refusal read has "
                        "changed could not be asked (%s)", getattr(project, "name", "?"), ref,
                        str(exc)[:160])
        out[ref] = verdict
    return out


def _questions_of(project) -> dict | None:
    from beeverforge.product import action_sessions

    try:
        return _keyed(action_sessions.open_by_card(project))
    except Exception as exc:  # noqa: BLE001 — not known, said
        log.warning("BEEVERFORGE_STARTABLE_UNREAD %s — the open conversations could not be read "
                    "(%s)", getattr(project, "name", "?"), str(exc)[:160])
        return None


def _by_hand_unaccepted(verdict, card) -> bool:
    """Whether the recorded refusal was for a criterion verified by hand that nobody accepted
    (`readiness.MANUAL_UNACCEPTED`), and the card still waits for that acceptance."""
    from beeverforge.product import contract, readiness

    try:
        kinds = {m.kind for m in map(contract.Missing.from_dict, verdict.missing or ()) if m}
        return readiness.MANUAL_UNACCEPTED in kinds and bool(readiness.awaits_acceptance(card))
    except Exception as exc:  # noqa: BLE001 — not said held by what could not be read
        log.info("BEEVERFORGE_STARTABLE_UNREAD a refusal for a manual acceptance could not be read "
                 "(%s)", str(exc)[:120])
        return False


def _refused(reading_: Reading, ref: str):
    """The start check's recorded refusal of `ref` that still holds it — its text unchanged since,
    taken at a gate (a refusal in shadow held nothing), and not forced over — or None."""
    from beeverforge.runtime import endings, ready

    verdict = (reading_.refusals or {}).get(ref)
    card = reading_.cards.get(ref)
    if verdict is None or card is None or verdict.ready or verdict.shadow \
            or verdict.kind == ready.FORCED or not verdict.digest:
        return None
    if _by_hand_unaccepted(verdict, card):
        # A PERSON'S ACCEPTANCE IS THE ONLY WAY OUT, never a change of the card's text: a line
        # written on the card (a comment's answer, a quoted passage) does not accept anything
        return verdict
    try:
        unchanged = verdict.digest == endings.digest(card)
    except Exception as exc:  # noqa: BLE001 — a card that cannot be digested is not said refused
        log.info("BEEVERFORGE_STARTABLE_UNREAD %s could not be digested (%s)", ref,
                 str(exc)[:120])
        return None
    return verdict if unchanged else None


def _theirs(text: str, language) -> bool:
    """Whether a record's free words may be quoted to a reader of `language`: when its words say
    they are that language; always when no reader's language is given (the operators', the
    role's)."""
    if language is None:
        return True
    from beeverforge.product.voice import _in_their_language

    return _in_their_language(text, language)


def _refusal_said(verdict, language) -> Why:
    """The recorded refusal, said in `language` from what it recorded: a question its text leaves
    open is said as that question — quoted only in its own language; what the check recorded as
    data in the reader's, and the rest said to be written on the card."""
    missing = tuple(getattr(verdict, "missing", ()) or ())
    date = str(getattr(verdict, "at", "") or "")[:10] or "?"
    said = str(getattr(verdict, "said", "") or "")
    kind, sentence = _refusal(date, missing, said, language)
    return Why(kind, sentence, date=date, quoted=said, missing=missing)


def _refusal(date: str, missing: tuple, said: str, language) -> tuple[str, str]:
    from beeverforge.product import contract, readiness

    items = [m for m in map(contract.Missing.from_dict, missing) if m is not None]
    asked = [m for m in items if m.kind == contract.UNCLEAR]
    if asked:
        question = dict(asked[0].what).get("question") or asked[0].needed
        if _theirs(question, language):
            return QUESTION, _say("question", language, date=date, question=question)
        return QUESTION, _say("question.bare", language, date=date)
    theirs = [m for m in items if language is None or contract.in_any_language(m)]
    if theirs:
        why = contract.sentence(theirs, language).rstrip(".")
        if len(theirs) < len(items):
            why = f"{why}; {_say('on_the_card', language)}"
    elif not items and said and _theirs(said, language):
        why = said.rstrip(".")
    else:
        why = _say("on_the_card", language) if (items or said) else "?"
    # A PERSON'S ACCEPTANCE IS THE ONE WAY OUT of a refusal for it: no change is said to lift it
    again = "" if any(m.kind == readiness.MANUAL_UNACCEPTED for m in items) else _say(
        "refused.again", language)
    return REFUSED, _say("refused", language, date=date, why=why) + again


def _awaiting_said(date: str, reason: str, finding: dict | None, language) -> str:
    """A card awaiting refinement, in `language`: since when, and what was found — quoted only
    when its words are the reader's language."""
    from beeverforge.contracts import refinement

    parts = refinement.parts_of(finding)
    words = " ".join(str(parts.get(k) or "") for k in ("needed", "unblocks")) if parts else reason
    if not words.strip() or not _theirs(words, language):
        return _say("refinement", language, date=date)
    return _endings_said(date, reason, finding, language)


def _endings_said(date: str, reason: str, finding: dict | None, language) -> str:
    from beeverforge.runtime import endings

    return endings.said_awaiting(endings.Ending(outcome="", reason=reason, at=date, digest="",
                                                finding=finding), language=language)


def _repository_said(home: str, why: Iterable[str], language) -> str:
    """Why a card of `home` does not start from this board: `why` is the reason's kind, then what
    the product declares."""
    kind, *declared = [str(w) for w in why] or ["undeclared"]
    listed = f" ({', '.join(f'`{d}`' for d in declared)})" if declared else ""
    return _say("one_place" if kind == "one_place" else "undeclared", language, home=home,
                declared=listed)


def said_in(why: Why, language) -> str:
    """`why` said again in `language`, from what it was said from (`Why.date`, `quoted`,
    `missing`, `finding`) — for a reason that travelled with the queue."""
    if why.kind == REPOSITORY:
        return _repository_said(why.quoted, why.missing, language)
    if why.kind == REFINEMENT and why.date:
        return _awaiting_said(why.date, why.quoted, why.finding, language)
    if why.kind in (REFUSED, QUESTION) and why.date:
        return _refusal(why.date, why.missing, why.quoted, language)[1]
    # NOTHING TO SAY IT AGAIN FROM: said only when its words are the reader's language
    if not why.said or _theirs(why.said, language):
        return why.said
    return _say("as_it_is", language)


def said_again(place, language) -> str:
    """Why a queued card is turned away (`pickup_order.Place`, or a `Turned`), in `language` —
    `""` for none. A reason with nothing to say it again from is said only when its words are the
    reader's language; else as the card will not start as it is."""
    whys = tuple(getattr(place, "turned_why", ()) or getattr(place, "whys", ()) or ())
    if not whys:
        text = str(place if isinstance(place, str) else getattr(place, "turned_away", "") or "")
        whys = (Why("", text),)
    return "; ".join(said_in(w, language) for w in whys)


def judge(ref, reading_: Reading, *, language=None) -> Startable:
    """Whether `ref` can start now, and every reason it does not — see the module. Pure."""
    from beeverforge.product.voice import waits_on_no_card
    from beeverforge.runtime import card_repo, circles

    ref = canonical_ref(ref)
    whys: list[Why] = []
    elsewhere = reading_.repositories.get(ref)
    if elsewhere is not None and elsewhere.kind != card_repo.UNREAD:
        why = (elsewhere.kind, *elsewhere.declared)
        whys.append(Why(REPOSITORY, _repository_said(elsewhere.home, why, language),
                        quoted=elsewhere.home, missing=why))
    ending = (reading_.awaiting or {}).get(ref)
    if ending is not None:
        whys.append(Why(REFINEMENT, _awaiting_said(ending.date, ending.reason, ending.finding,
                                                   language),
                        date=ending.date, quoted=ending.reason, finding=ending.finding))
    refused = _refused(reading_, ref) if ending is None else None
    if refused is not None:
        whys.append(_refusal_said(refused, language))
    if ending is None and refused is None and ref in (reading_.questions or {}):
        whys.append(Why(ASKED, _say("asked", language)))
    circle = reading_.circles.get(ref)
    if circle:
        whys.append(Why(CIRCLE, circles.said(circle, card=ref, language=language),
                        tuple(circle)))
    front = reading_.fronts.get(ref)
    if front:
        whys.append(Why(FRONT, waits_on_no_card(front, language=language).rstrip(".")))
    held, words = reading_.waits.get(ref, ([], []))
    if words and not circle:
        quoted = "; ".join(f"“{' '.join(str(w).split())}”" for w in words)
        whys.append(Why(WAIT_UNREAD, _say("words", language, words=quoted)))
    if held and not circle:
        deps = ", ".join(ref_label(d) for d in held)
        whys.append(Why(WAITS, _say("waits", language, deps=deps), tuple(held)))
    if ref in reading_.vague:
        of = str(getattr(reading_.cards.get(ref), "earlier_text", "") or "")
        whys.append(Why(VAGUE, _say("earlier_text", language, requirement=of) if of
                        else _say("vague", language)))
    if ref in reading_.persons:
        whys.append(Why(A_PERSON, _say("a_person", language)))
    verdict = (reading_.checked or {}).get(ref)
    if verdict is not None:
        whys.append(Why(NOT_READY, " ".join(str(getattr(verdict, "reason", "") or "").split())))
    unknown = [*(["record"] if reading_.awaiting is None or reading_.refusals is None else []),
               *(["repository"] if elsewhere is not None and elsewhere.kind == card_repo.UNREAD
                 else [])]
    return Startable(ref=ref, whys=tuple(whys), unknown=tuple(unknown))


def of(project, tickets, refs, *, language=None, **given) -> dict[str, Startable]:
    """`{ref: Startable}` for every one of `refs`, out of ONE reading (`read`)."""
    found = read(project, tickets, refs, **given)
    return {canonical_ref(r): judge(r, found, language=language) for r in refs or ()
            if canonical_ref(r)}


def turned_away(project, cards: Mapping[str, object], *, language=None) -> dict[str, str]:
    """`{ref: why}` for each of `cards` (`{ref: contract Ticket}`, the queue as read) that a start
    door turns away as it is (`TURNED_AWAY`) — from the cards' record and the recorded verdicts,
    one read of each. `{}` when nothing holds one, or the record could not be read (said in the
    log: a card is never said to be turned away on what could not be read)."""
    keyed = {canonical_ref(r): c for r, c in cards.items() if canonical_ref(r)}
    if not keyed:
        return {}
    found = Reading(cards=keyed, awaiting=_awaiting_of(project, keyed),
                    refusals=_refusals_of(project, list(keyed)), questions={},
                    repositories=repositories_of(project, keyed))
    out = {}
    for ref in keyed:
        whys = judge(ref, found, language=language).turned_away
        if whys:
            out[ref] = Turned(whys)
    return out
