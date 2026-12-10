"""Needs action is a CONVERSATION, not a form (#1033; ADR-0048 as amended).

Each block, or expected block, that the Tech Lead raised and the PO could not settle from the record
is a chat session of kind `action`, registered with the product's shared conversations
(`product/shared.py`) and readable by the person asked and the product's admins only. "Needs action
is almost a filter of these sessions": the list is the sessions that are not settled, and each can
be opened from there or from the conversation list.

THE KEY IS STABLE PER QUESTION. It is made from the card (`shared.action_key`), and a follow-up
question on the same card — or on the same requirement, whatever its card — finds the conversation
that exists and REOPENS it: the line is appended and the session is open again, never a second
conversation about one thing.

SEEDED WITH THE EXCHANGE, as transcript lines: the Tech Lead's question (role `techlead`), what
the PO looked for in the record and found (role `agent`), and the PO's line to the person (role
`agent`). The card's own comment still happens (`runtime/temporal/asks.py`); the two paths
coexist, and an answer given on either settles both:

  - IN THE CONVERSATION the person says it in their own words, the PO holds it and stages ONE
    confirmation, "your answer for the Tech Lead" (kind `tl_answer`). On yes, `give_answer` does
    exactly what the sweep does for an answer on the card (`asks.apply_answer`): the decision on
    the requirement, the answer on the card, the card requeued or its job resumed — and then the
    Tech Lead's acknowledgement line is appended and the session is marked settled;
  - ON THE CARD, the sweep reads it as ever and calls `settle_card`, which marks the session settled
    with a line saying where it was answered.

THE GROUPS: `now` (a card is stopped), `soon` (a queued card is expected to stop), `gate` (a card
was not accepted into To do). A `gate` question belongs to a card still in Backlog: it is asked in
the conversation and on the card, but nothing parks the card and no sweep reads the card for it —
the Tech Lead is asked to queue it again, and checks once more.

NOTHING HERE RAISES to its caller except `give_answer`, which says what it could not do.
"""

from __future__ import annotations

import logging
import re
import threading

from beeverforge.product import shared

log = logging.getLogger("beeverforge.product.action_sessions")

NOW, SOON, GATE = "now", "soon", "gate"
GROUPS = (NOW, SOON, GATE)
#: The four kinds of block the product owner is asked about, said as the page words them.
DECISION, YES_NO, DOCUMENT, NOT_READY = "decision", "yes-no", "document", "not-ready"
KINDS = (DECISION, YES_NO, DOCUMENT, NOT_READY)
#: How many lines a conversation shows as "the last line" (cut), and how much of an answer is kept
#: in the registry.
MAX_LAST = 160
MAX_ANSWER = 600

#: HOW A QUESTION IS RECOGNISED, per language the product speaks (a recogniser, with its English
#: beside it): one a yes or a no settles, and one that asks for material the builder cannot open.
_RECOGNISE = {
    "yes-no": {
        "en": r"is|are|does|do|did|can|could|should|shall|will|would|must|has|have",
        "pt-BR": r"[eé]|s[aã]o|pode|devo|deve|devemos|vale|existe|h[aá]|tem|precisa",
    },
    "material": {
        "en": r"document|table|section|attachment|spreadsheet|the file|which part|cannot open",
        "pt-BR": r"documento|tabela|se[cç][aã]o|anexo|planilha|arquivo|qual parte",
    },
}
_YES_NO = re.compile(r"^\s*(?:" + "|".join(_RECOGNISE["yes-no"].values()) + r")\b",
                     re.IGNORECASE)
_MATERIAL = re.compile(r"\b(?:" + "|".join(_RECOGNISE["material"].values()) + r")\b",
                       re.IGNORECASE)


def kind_of(question: str, *, group: str, trigger: str = "") -> str:
    """Which of the four kinds of block `question` is: a card not ready to build (`gate`, or the
    start check's own question), a missing document (material the builder cannot open), a yes or a
    no, or a decision."""
    text = " ".join(str(question or "").split())
    if group == GATE or trigger == "gate":
        return NOT_READY
    if trigger == "material" or _MATERIAL.search(text):
        return DOCUMENT
    if text.endswith("?") and _YES_NO.match(text) and " or " not in text.lower():
        return YES_NO
    return DECISION


def _say(key: str, language, **params) -> str:
    from beeverforge.techlead import voice

    return voice.say(voice.NARRATION, key, language, **params)


def _shown(ref) -> str:
    return f"#{str(ref or '').strip().lstrip('#')}"


def _product(project) -> str:
    from beeverforge.product.key import product_key

    return product_key(project)


# ── finding a session ──────────────────────────────────────────────────────────────────────────

def find(product: str, *, card: str = "", requirement: str = "") -> shared.Shared | None:
    """The needs-action conversation of this card or, when no card is given, of this requirement
    (one that is about the requirement and no card) — settled or not, because a follow-up REOPENS
    it. A card never takes the conversation of another card of its requirement."""
    mine = [i for i in shared.listed(product) if i.kind == shared.KIND_ACTION]
    card, requirement = _bare(card), str(requirement or "").strip()
    for item in mine:
        about = item.about
        if card and (about.get("card") == card or card in (about.get("cards") or [])):
            return item
    # THE REQUIREMENT'S OWN CONVERSATION, never another card's (review of #1060): a card matched
    # nothing, and the fallback gave it the conversation of a sibling card, replacing its card,
    # question and requester, so the sibling lost its access and its loop was never answered.
    # Only a conversation that is about the requirement and no card is found by the requirement.
    if requirement and not card:
        for item in mine:
            if (str(item.about.get("requirement") or "") == requirement
                    and not item.about.get("card") and not item.about.get("cards")):
                return item
    return None


def _bare(ref) -> str:
    return str(ref or "").strip().lstrip("#")


def thread_of_card(project, card: str) -> str:
    """The OPEN needs-action conversation of `card`, or "" — what the board says of a stopped
    card, and what a request the Tech Lead put to the person answers with."""
    try:
        item = find(_product(project), card=card)
    except Exception as exc:  # noqa: BLE001 — the board stands without it, and the log says why
        log.warning("BEEVERFORGE_NEEDS_ACTION_UNREAD product=%s (%s)", _product(project),
                    str(exc)[:120])
        return ""
    return item.key if item is not None and not item.about.get("settled_at") else ""


def open_by_card(project) -> dict[str, str]:
    """`{card: thread}` for every open needs-action conversation of the product — the board's."""
    out: dict[str, str] = {}
    try:
        for item in shared.listed(_product(project)):
            if item.kind != shared.KIND_ACTION or item.about.get("settled_at"):
                continue
            for card in [item.about.get("card"), *(item.about.get("cards") or [])]:
                if card:
                    out.setdefault(str(card), item.key)
    except Exception as exc:  # noqa: BLE001 — said; the board draws without the links
        log.warning("BEEVERFORGE_NEEDS_ACTION_UNREAD product=%s (%s)", _product(project),
                    str(exc)[:120])
    return out


# ── opening, and reopening ─────────────────────────────────────────────────────────────────────

def _now():
    from datetime import UTC, datetime

    return datetime.now(UTC)


#: The latest moment a line was stamped with in this process (`_moment`) — one value, under a lock.
_LAST_STAMPED = None
_LAST_LOCK = threading.Lock()


def _moment(offset: int = 0) -> str:
    """Now, and `offset` milliseconds on: a row is keyed by its moment and its role, so lines
    written in one breath must not share one or the later replaces the earlier.

    NEVER BEFORE A LINE ALREADY STAMPED: the seed's second and third lines are 1 and 2 ms ahead,
    and a line written within those 2 ms — the Tech Lead saying the card was answered — sorted
    before them, so the conversation read its acknowledgement above its question (the CI of
    #1061). Each moment is after the last one this process handed out."""
    from datetime import timedelta

    global _LAST_STAMPED
    with _LAST_LOCK:
        moment = _now() + timedelta(milliseconds=offset)
        if _LAST_STAMPED is not None and moment <= _LAST_STAMPED:
            moment = _LAST_STAMPED + timedelta(microseconds=1)
        _LAST_STAMPED = moment
    return moment.isoformat()


def _record(project, thread: str, role: str, text: str, *, actor: str, offset: int = 0) -> None:
    from beeverforge.memory import transcript

    if not transcript.record(project, thread=thread, role=role, text=text, actor=actor,
                             at=_moment(offset)):
        log.warning("BEEVERFORGE_NEEDS_ACTION_LINE_NOT_RECORDED thread=%s role=%s — the "
                    "conversation is open and this line is missing", thread, role)


def open_session(project, *, ticket=None, to_person: list[str], found: str = "",
                 trigger: str = "", group: str = NOW, requester: str = "", marker: str = "",
                 language=None, asked_at: str = "", requirement: str | int = "",
                 title: str = "") -> str:
    """Open — or reopen — the conversation bound to the question `to_person` about `ticket` (or,
    with no ticket, about the `requirement` that cannot be accepted), and seed it. Returns its
    thread; RAISES when the registry cannot be written (the caller logs it: the card's comment is
    the path that still stands).

    `found` is what the PO looked for in the record and found, as a sentence; `marker` is the
    question's own mark on the card. A repeat of the same marker is the same question and appends
    nothing."""
    card = _bare(getattr(ticket, "id", ""))
    from beeverforge.product.readiness import requirement_of

    requirement = str(requirement or (requirement_of(ticket) if ticket is not None else "") or "")
    if not card and not requirement.isdigit():
        raise ValueError("a needs-action conversation is about a card or a requirement; "
                         f"got neither (requirement={requirement!r})")
    subject = _shown(card) if card else f"REQ-{int(requirement):04d}"
    questions = [q for q in (" ".join(str(x).split()) for x in to_person) if q][:4]
    product = _product(project)
    existing = find(product, card=card, requirement=requirement) if card or requirement else None
    if (existing is not None and marker and existing.about.get("marker") == marker
            and not existing.about.get("settled_at")):
        return existing.key
    seed = f"card:{card}" if card else f"req:{requirement}"
    key = existing.key if existing is not None else shared.action_key(product, seed)
    group = group if group in GROUPS else NOW
    kind = kind_of(questions[0] if questions else "", group="now" if not card else group,
                   trigger=trigger)
    named = title or str(getattr(ticket, "title", "") or "")
    title = f"{subject} {named.strip()}".strip()
    about = {"card": card, "requirement": requirement or "", "group": group, "kind": kind,
             "question": " / ".join(questions), "questions": questions,
             "requester": requester, "marker": marker,
             "trigger": trigger, "asked_at": asked_at, "blocks": _say(
                 f"action.blocks.{'requirement' if not card else group}", language, card=subject),
             "settled_at": "", "settled_by": "", "settled_where": "", "answer": ""}
    item, reopened = shared.ensure_action(product, key, name=title or subject,
                                          by=requester or "techlead", about=about, at=asked_at)
    bullets = "\n".join(f"- {q}" for q in questions)
    _record(project, item.key, "techlead", _say(
        "action.seed.reopened" if reopened else "action.seed.question", language,
        card=subject, questions=bullets), actor="techlead")
    _record(project, item.key, "agent", _say("action.seed.found", language, found=found or _say(
        "action.seed.found-nothing", language)), actor="po", offset=1)
    _record(project, item.key, "agent", _say("action.seed.po", language,
                                             who=requester or "you"), actor="po", offset=2)
    return item.key


def _person_blocked(blocked) -> bool:
    from beeverforge.product.techlead_asks import PERSON_KINDS

    return bool(set(blocked.kinds) & PERSON_KINDS)


def _situation(blocked) -> str:
    import hashlib

    raw = "|".join(blocked.kinds) + "||" + "|".join(";".join(a) for a in blocked.about)
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def sync_expected(project, blocked: list, cards: list, *, judged: set[str] | None = None,
                  complete: bool = True, language=None) -> None:
    """The Tech Lead's `will-stop` finding as conversations (flow v2 lot 5): a queued card the start
    check says will stop — on something only a person can settle — opens a `soon` session, WITHOUT
    parking the card, once per card and situation (the marker is the situation; the same one,
    open, or settled by an answer, is not raised again; one settled as "cleared" is reopened when
    the same block returns). A `soon` session is settled when its card was JUDGED this round and
    is not blocked, or is no longer in the queue (it started) and the queue was read `complete`.
    `judged` is the refs the start check could really judge (`sight.judge`): a round whose check
    raised for a card says nothing about it. None means every card of `cards`. A card with no
    one to ask opens nothing, as `ask_first` does. NEVER RAISES."""
    from beeverforge.contracts.ticket import tracker_requester_of
    from beeverforge.product.techlead_asks import questions_for

    try:
        product = _product(project)
        by_ref = {_bare(getattr(c, "id", "")): c for c in cards}
        live = set()
        judged = set(by_ref) if judged is None else {_bare(r) for r in judged}
        for found in blocked:
            ref = _bare(found.ref)
            card = by_ref.get(ref)
            if card is None or not _person_blocked(found):
                continue
            live.add(ref)
            mark = _situation(found)
            item = find(product, card=ref)
            if item is not None and ((item.about.get("marker") == mark
                                      and item.about.get("settled_where") != "cleared")
                                     or (item.about.get("group") != SOON
                                         and not item.about.get("settled_at"))):
                continue
            requester = tracker_requester_of(card)
            if not requester:
                log.info("BEEVERFORGE_NEEDS_ACTION_NOBODY_TO_ASK card=%s -- a card with no "
                         "requester opens no soon session", ref)
                continue
            open_session(project, ticket=card, to_person=questions_for(found, card, language),
                         trigger="gate", group=SOON, requester=requester,
                         marker=mark, language=language, found=found.reason,
                         asked_at=_moment())
        for item in shared.listed(product):
            if (item.kind == shared.KIND_ACTION and item.about.get("group") == SOON
                    and not item.about.get("settled_at") and item.about.get("card") not in live
                    and (item.about.get("card") in judged
                         or (complete and item.about.get("card") not in by_ref))):
                _record(project, item.key, "techlead",
                        _say("action.ack.cleared", language, card=_shown(item.about.get("card"))),
                        actor="techlead", offset=10)
                _settle(project, item, where="cleared", by="techlead", answer="")
    except Exception as exc:  # noqa: BLE001 — the finding is said as before; the log says this
        log.warning("BEEVERFORGE_NEEDS_ACTION_NOT_SYNCED product (%s)", str(exc)[:160])


def open_requirement_session(project, *, number: int, title: str, questions: list[str],
                             requester: str, language=None) -> str:
    """A requirement that cannot be accepted until its open questions are answered (flow v2 lot 5):
    a `gate` conversation about the requirement, no card, seeded with the questions. Its answer is
    recorded as a decision on the requirement (`give_answer`). RAISES as `open_session` does.

    NOTHING OPENS A GATE ON A REQUIREMENT THAT IS ACCEPTED: a proposal is written as proposed, and
    its questions open this. A requirement accepted meanwhile (an admin forcing it, or a question
    added afterwards by hand) is answered with the line that says it stays accepted - read when
    the answer is given (`give_answer`), not when the conversation was opened."""
    return open_session(project, to_person=questions, group=GATE, requirement=number,
                        title=title, requester=str(requester or "").strip("<@>"),
                        language=language, asked_at=_moment())


def after_a_proposal(project, result, draft, *, asked_by: str, language=None) -> str:
    """A requirement just proposed with open questions only the requester or an admin can answer
    opens its `gate` conversation. "" when it has none, was not written now, or could not be
    opened (said in the log: the questions are in the requirement all the same)."""
    questions = [q for q in getattr(draft, "questions", []) or [] if str(q).strip()]
    number = getattr(result, "number", 0)
    if not questions or not getattr(result, "ok", False) or getattr(result, "existed", False):
        return ""
    if not number:
        return ""
    try:
        return open_requirement_session(project, number=int(number), title=draft.title,
                                        questions=questions, requester=asked_by,
                                        language=language)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.warning("BEEVERFORGE_NEEDS_ACTION_NOT_OPENED requirement=%s (%s)", number,
                    str(exc)[:160])
        return ""


# ── composing the answer ───────────────────────────────────────────────────────────────────────

_PROMPT = """You are the product role. The Tech Lead asked the person a question the record could \
not settle, and the person is talking it through with you.

Question: {question}

Dialogue so far:
{dialogue}

Latest message: {latest}

Decide whether the person has now settled the point. If so, write what you will pass on to the \
Tech Lead: one or two plain sentences that use only what the person said, never what you assume. \
Write it in {record} (the key "record") and the same text in {person} (the key "person").
{open_questions}Reply with ONLY a JSON object: {shape}."""

_SHAPE = '{"settled": true|false, "record": "...", "person": "..."}'

#: WHICH OF THE OPEN QUESTIONS THE ANSWER SETTLES is said by the model that composes the answer, by
#: INDEX — never found by comparing words, which settles a question the person never answered
#: because it resembles one they did.
_OPEN_QUESTIONS = """The requirement's open questions, numbered:
{numbered}
In the key "settles" list the numbers of the questions the person's answers settle: only those the \
person answered, and an empty list when none. {spoken}
"""
_SHAPE_WITH_QUESTIONS = ('{{"settled": true|false, "record": "...", "person": "...", '
                         '"settles": [numbers]{spoken_key}}}')
_SPOKEN = ('In the key "spoken" write every one of the numbered questions in {person}, entry for '
           "entry, in the same order.")


def numbered(questions) -> str:
    return "\n".join(f"{n}. {q}" for n, q in enumerate(questions, 1))


def open_questions_block(questions, *, person: str, record: str) -> tuple[str, str]:
    """`(text, shape)` — the part of a prompt that asks which of `questions` the answer settles,
    and the JSON shape that includes it. The questions are said in the person's language too when
    it is not the record's."""
    spoken = bool(person) and person != record
    text = _OPEN_QUESTIONS.format(numbered=numbered(questions),
                                  spoken=_SPOKEN.format(person=person) if spoken else "")
    shape = _SHAPE_WITH_QUESTIONS.format(spoken_key=', "spoken": ["..."]' if spoken else "")
    return text, shape


def settled_questions(got: dict, questions) -> list[str]:
    """The questions `got["settles"]` names, by their 1-based index in `questions`: an index that
    names no question (zero, past the end, a word, a boolean) names nothing, the question is left
    open, and the entry is SAID in the log - an answer that names a question the platform cannot
    find is never dropped quietly. No `settles`, or an empty list, names nothing and says
    nothing: an answer may settle none of them."""
    named = got.get("settles")
    if named is None or named == []:
        return []
    if not isinstance(named, list):
        _said_unmatched([named], len(questions))
        return []
    picked: list[str] = []
    unmatched = []
    for n in named:
        if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= len(questions):
            if questions[n - 1] not in picked:
                picked.append(questions[n - 1])
        else:
            unmatched.append(n)
    if unmatched:
        _said_unmatched(unmatched, len(questions))
    return picked


def _said_unmatched(entries: list, count: int) -> None:
    log.warning("BEEVERFORGE_GATE_QUESTIONS_NOT_MATCHED %d entr%s of the answer's settles name no "
                "question of the %d open (%s) - they settle nothing and stay open",
                len(entries), "y" if len(entries) == 1 else "ies", count,
                ", ".join(repr(e)[:40] for e in entries[:5]))


def spoken_questions(got: dict, questions) -> dict[str, str]:
    """`{question: the question in the person's language}` where the model gave one entry for each
    question, in order — `{}` otherwise (the record's own words are said then)."""
    spoken = got.get("spoken")
    if not isinstance(spoken, list) or len(spoken) != len(questions):
        return {}
    return {q: " ".join(str(w).split()) for q, w in zip(questions, spoken, strict=True)
            if str(w).strip()}


def ask_the_model(project, module, prompt: str) -> str:
    """One call of the product role (`engine.consult`: the factory's own question, never a person's
    turn) — its text. RAISES when the role could not answer."""
    from beeverforge.product import engine

    answer = engine.consult(project, prompt, context="a needs-action conversation", module=module)
    if not getattr(answer, "ok", False):
        raise RuntimeError(str(getattr(answer, "error", "") or "the role could not answer"))
    return str(getattr(answer, "text", "") or "")


def _json_of(text: str) -> dict | None:
    import json

    raw = str(text or "")
    start, end = raw.find("{"), raw.rfind("}")
    try:
        found = json.loads(raw[start:end + 1]) if 0 <= start < end else None
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def compose_answer(project, module, *, question: str, dialogue: str, latest: str,
                   record_language: str, person_language: str,
                   questions=()) -> dict | None:
    """What the PO will pass to the Tech Lead, composed from the WHOLE dialogue by one model call:
    `{"record": …, "shown": …, "settles": […], "spoken": {…}}` in the record's language and the
    person's — or None when the PO judges the point not yet settled. RAISES when the model could
    not be asked.

    `questions` are the open questions of the requirement the conversation is about (a gate
    session): the same call says WHICH of them the answer settles, by index (`settles`, as the
    questions' texts), and says them in the person's language (`spoken`)."""
    record, person = record_language or "en", person_language or record_language or "en"
    questions = [str(q) for q in questions or ()]
    block, shape = (open_questions_block(questions, person=person, record=record)
                    if questions else ("", _SHAPE))
    prompt = _PROMPT.format(question=question, dialogue=dialogue.strip() or "(nothing yet)",
                            latest=latest, record=record, person=person,
                            open_questions=block, shape=shape)
    got = _json_of(ask_the_model(project, module, prompt))
    if not got or got.get("settled") is not True:
        return None
    said = " ".join(str(got.get("record") or "").split())[:MAX_ANSWER]
    shown = " ".join(str(got.get("person") or "").split())[:MAX_ANSWER] or said
    if not said:
        return None
    return {"record": said, "shown": shown, "settles": settled_questions(got, questions),
            "spoken": spoken_questions(got, questions)}


# ── the list ───────────────────────────────────────────────────────────────────────────────────

def row_of(item: shared.Shared, *, turns: int = 0, last: str = "", last_ts: str = "") -> dict:
    """One needs-action row, as the page draws it: the thread and title, what it blocks (a plain
    sentence), the group, the requirement and the card, since when, whether it is settled, the last
    line — and who raised it."""
    about = item.about
    return {"thread": item.key, "title": item.name, "kind": about.get("kind", DECISION),
            "blocks": about.get("blocks", ""), "group": about.get("group", NOW),
            "requirement": about.get("requirement", ""), "card": about.get("card", ""),
            "cards": list(about.get("cards") or []), "since": about.get("asked_at")
            or item.created_at, "settled": bool(about.get("settled_at")),
            "settled_at": about.get("settled_at", ""), "settled_where": about.get(
                "settled_where", ""), "raised_by": "techlead", "looked_in_the_record": True,
            "question": about.get("question", ""), "turns": turns, "last": last[:MAX_LAST],
            "last_ts": last_ts or item.created_at}


# ── settling ───────────────────────────────────────────────────────────────────────────────────

def _settle(project, item: shared.Shared, *, where: str, by: str, answer: str) -> bool:
    from datetime import UTC, datetime

    done = shared.settle_action(
        _product(project), item.key, settled_at=datetime.now(UTC).isoformat(timespec="seconds"),
        settled_by=by, settled_where=where, answer=" ".join(str(answer or "").split())[:MAX_ANSWER])
    return done is not None


def settle_card(project, card: str, *, by: str, answer: str, language=None) -> list[str]:
    """The answer was given ON THE CARD (the sweep read it): the card's open conversation is
    settled, with the Tech Lead's line saying where it was answered. Returns the threads settled;
    a card with no conversation settles none, and a registry that cannot be read is logged."""
    try:
        item = find(_product(project), card=card)
        if item is None or item.about.get("settled_at"):
            return []
        _record(project, item.key, "techlead", _say(
            "action.ack.card", language, who=by or "the requester", card=_shown(card)),
            actor="techlead", offset=10)
        return [item.key] if _settle(project, item, where="card", by=by, answer=answer) else []
    except Exception as exc:  # noqa: BLE001 — the card is answered; the log says what was left
        log.warning("BEEVERFORGE_NEEDS_ACTION_NOT_SETTLED card=%s (%s) — the answer stands on "
                    "the card and the conversation still shows as open", card, str(exc)[:120])
        return []


def session_of(project, thread: str) -> shared.Shared | None:
    """The needs-action conversation `thread` of this product, or None when it is not one."""
    try:
        item = shared.get(_product(project), thread) if shared.is_shared_key(thread) else None
    except Exception as exc:  # noqa: BLE001 — said, and a conversation is then not one
        log.warning("BEEVERFORGE_NEEDS_ACTION_UNREAD product=%s (%s)", _product(project),
                    str(exc)[:120])
        return None
    return item if item is not None and item.kind == shared.KIND_ACTION else None


def is_the_person_asked(project, item: shared.Shared, user: str) -> bool:
    """Whether `user` is the person the needs-action conversation `item` asked — as the product
    area names them, or as the tracker does (`Project.people`). An admin reads the conversation,
    and is not the person asked for it."""
    from beeverforge.product.requester import forge_identity_for

    try:
        identity = forge_identity_for(project, user)
    except Exception as exc:  # noqa: BLE001 — "" is the narrow reading: only the id itself
        log.info("could not map %s to a tracker identity (%s)", user, str(exc)[:80])
        identity = ""
    return shared.may_read(item, user, admin=False, identity=identity)


def is_open(project, thread: str) -> bool:
    item = session_of(project, thread)
    return item is not None and not item.about.get("settled_at")


# ── the gate of a requirement ──────────────────────────────────────────────────────────────────

class Gate:
    """A requirement's open `gate` conversation and the questions its document still leaves open."""

    def __init__(self, thread: str, questions: list[str]):
        self.thread, self.questions = thread, questions


def _gate_session(project, number) -> shared.Shared | None:
    """The OPEN `gate` conversation about requirement `number` — one with no card, not settled. A
    registry that cannot be read is said in the log and is no gate (`BEEVERFORGE_GATE_UNREAD`):
    the questions stay in the requirement's document."""
    try:
        for item in shared.listed(_product(project)):
            about = item.about
            if (item.kind == shared.KIND_ACTION and str(about.get("requirement") or "") == str(
                    number) and not about.get("card") and about.get("group") == GATE
                    and not about.get("settled_at")):
                return item
    except Exception as exc:  # noqa: BLE001 — said; nothing is held back on a registry we cannot read
        log.warning("BEEVERFORGE_GATE_UNREAD product=%s requirement=%s (%s) — an acceptance is "
                    "not held for open questions this way", _product(project), number,
                    str(exc)[:120])
    return None


def gate_of(project, number: int, body: str) -> Gate | None:
    """The gate holding requirement `number` — its open conversation, while its document (`body`)
    still has an open question — or None."""
    from beeverforge.product.corpus import open_questions

    questions = open_questions(body or "")
    item = _gate_session(project, number) if questions else None
    return Gate(item.key, questions) if item is not None else None


def the_gate_of_a_conversation(project, thread: str, number) -> shared.Shared | None:
    """The gate session `thread` IS, when it is the open gate of requirement `number` — the
    conversation a decision was taken in. None for any other conversation."""
    item = session_of(project, thread) if thread else None
    if (item is None or item.about.get("settled_at") or item.about.get("card")
            or str(item.about.get("requirement") or "") != str(number)):
        return None
    return item


def session_questions(item: shared.Shared) -> list[str]:
    """The open questions of a gate session, as it keeps them — those of a session opened before it
    kept a list are read from its `question`."""
    kept = [str(q) for q in item.about.get("questions") or [] if str(q).strip()]
    if kept:
        return kept
    return [q for q in str(item.about.get("question") or "").split(" / ") if q.strip()]


_WHICH = """You are the product role. A person settled something about requirement {number} and \
you are recording it as a decision.

Decision: {decision}

The requirement's open questions, numbered:
{numbered}
Reply with ONLY a JSON object: {{"settles": [numbers]{spoken_key}}}. In "settles" list the numbers \
of the questions this decision answers: only those it answers, and an empty list when \
none.{spoken}"""


def which_it_settles(project, module, *, number: int, questions: list[str], decision: str,
                     person_language: str, record_language: str) -> tuple[list[str], dict]:
    """`(the questions the decision answers, the questions in the person's language)` — one model
    call that names the questions by INDEX. RAISES when the model could not be asked; an answer
    that names nothing readable is an empty list."""
    spoken = bool(person_language) and person_language != record_language
    prompt = _WHICH.format(
        number=number, decision=decision, numbered=numbered(questions),
        spoken_key=', "spoken": ["..."]' if spoken else "",
        spoken=(" In \"spoken\" write every numbered question in " + person_language
                + ", entry for entry, in the same order.") if spoken else "")
    got = _json_of(ask_the_model(project, module, prompt)) or {}
    return settled_questions(got, questions), spoken_questions(got, questions)


def after_an_answer(project, module, number: int, *, language=None, spoken=None,
                    by: str = "") -> str:
    """What the gate conversation of requirement `number` says after an answer was recorded: the
    document is read again, and when no question is open the session is SETTLED with the closing
    line (the line is returned); while some remain the session lists only those, and the next one
    is said alone, in the person's language, with a count of the rest. "" when the requirement has
    no open gate conversation. A document that cannot be read leaves the session as it is, in the
    log (`BEEVERFORGE_GATE_NOT_ADVANCED`)."""
    from beeverforge.product.corpus import ACCEPTED, open_questions
    from beeverforge.product.voice import next_question, questions_settled

    item = _gate_session(project, number)
    if item is None:
        return ""
    try:
        req = module.context().corpus.by_number(int(number))
        left = open_questions(str(getattr(req, "body", "") or "")) if req is not None else None
    except Exception as exc:  # noqa: BLE001 — said below; the answer stands in the document
        log.warning("BEEVERFORGE_GATE_NOT_ADVANCED requirement=%s (%s)", number, str(exc)[:120])
        return ""
    if left is None:
        log.warning("BEEVERFORGE_GATE_NOT_ADVANCED requirement=%s (the requirement was not "
                    "found)", number)
        return ""
    # THE ANSWER IS ALREADY WRITTEN when this runs, from a confirmation that has been consumed: a
    # registry or a lock that fails here must not report the decision as failed - it is said in
    # the log, and the conversation is advanced by the next answer
    try:
        if not left:
            # A REQUIREMENT ACCEPTED MEANWHILE IS NOT TOLD IT CAN BE ACCEPTED: its status is read
            # here, from the document just read for its questions, when the answer is given
            said = questions_settled(number=int(number), language=language,
                                     accepted=getattr(req, "status", "") == ACCEPTED)
            _record(project, item.key, "techlead", said, actor="techlead", offset=10)
            shared.update_action(_product(project), item.key, question="", questions=[])
            _settle(project, item, where="conversation", by=by, answer="")
            return said
        shared.update_action(_product(project), item.key, question=" / ".join(left),
                             questions=left)
        first = (spoken or {}).get(left[0]) or left[0]
        said = next_question(number=int(number), question=first, more=len(left) - 1,
                             language=language)
        _record(project, item.key, "agent", said, actor="po", offset=10)
        return said
    except Exception as exc:  # noqa: BLE001 - see above
        log.warning("BEEVERFORGE_GATE_NOT_ADVANCED requirement=%s (the session could not be "
                    "updated: %s)", number, str(exc)[:120])
        return ""


def settle_forced(project, number: int, *, by: str, language=None) -> None:
    """The gate conversation of requirement `number`, settled because an admin accepted it with
    questions open: the closing line says so, and the session says where it was settled. A
    registry that cannot be written is in the log."""
    from beeverforge.product.voice import forced_closing

    item = _gate_session(project, number)
    if item is None:
        return
    try:
        _record(project, item.key, "techlead", forced_closing(number=int(number),
                                                              language=language),
                actor="techlead", offset=10)
        _settle(project, item, where="forced", by=by, answer="")
    except Exception as exc:  # noqa: BLE001 — the requirement is accepted; the log says the rest
        log.warning("BEEVERFORGE_GATE_NOT_SETTLED requirement=%s (%s) — the conversation still "
                    "shows as open", number, str(exc)[:120])


# ── the answer, given in the conversation ──────────────────────────────────────────────────────

class Given:
    """What `give_answer` did: `ok`, a `detail` when not, and the sentence the Tech Lead said in
    the conversation (`ack`) — or `already`, where it was already settled."""

    def __init__(self, ok: bool, *, detail: str = "", ack: str = "", already: str = "",
                 refusal: str = ""):
        self.ok, self.detail, self.ack, self.already = ok, detail, ack, already
        self.refusal = refusal
        self.existed, self.ref, self.url = bool(already), "", ""


def give_answer(project, module, entry: dict, *, by: str) -> Given:
    """The person's confirmed answer, given to the Tech Lead: what the sweep does for an answer on
    the card (`asks.apply_answer`) — the decision on the requirement, the answer written on the
    card, the card requeued or its parked job resumed — then the Tech Lead's acknowledgement in the
    conversation and the session marked settled.

    A document attached in the conversation is filed and cited first, as `from_chat` does, so the
    card carries where it is. NEVER SETTLES A QUESTION THAT DID NOT LAND: a decision that was not
    written, or a card the door refused, is `ok=False` with what happened, and the session stays
    open."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import CARD_QUESTION, waiting
    from beeverforge.runtime.temporal import asks

    language = getattr(project, "language", None)
    item = session_of(project, str(entry.get("thread") or ""))
    if item is None:
        return Given(False, detail="there is no needs-action conversation for this answer.")
    if item.about.get("settled_at"):
        return Given(True, already=_where_settled(item))
    card = str(item.about.get("card") or entry.get("card") or "")
    text = " ".join(str(entry.get("text") or "").split())
    filed = _file_the_documents(module, project, entry, by=by)
    if filed:
        text = f"{text} ({'; '.join(filed)})".strip()
    gate = item.about.get("group") == GATE or not card
    loop = None
    if not gate:
        try:
            loop = next((x for x in waiting(loop_store.read(project.name), kind=CARD_QUESTION)
                         if _bare(x.subject) == _bare(card)), None)
        except Exception as exc:  # noqa: BLE001 — a ledger that cannot be read settles nothing
            return Given(False, detail=f"the question's record could not be read ({str(exc)[:80]})")
        if loop is None:
            # answered on the card meanwhile, or never parked: the session follows the card
            _settle(project, item, where="card", by=by, answer=text)
            return Given(True, already=_where_settled(shared.get(_product(project), item.key)
                                                      or item))
    applied = (asks.apply_the_answer_on_the_card(
        project, module._tracker(), card, question=str(item.about.get("question") or ""),
        requirement=str(item.about.get("requirement") or ""), answer=text, who=by,
        lang=language, settles=[str(q) for q in entry.get("settles") or []]) if gate
        else asks.apply_answer(
        project, module._tracker(), loop, answer=text, who=by, lang=language,
        now=asks.stamp()))
    if applied.refused:
        return Given(False, detail=applied.refused, refusal=applied.refusal)
    number = str(item.about.get("requirement") or "")
    if not card:
        ack = _say("action.ack.requirement-accepted" if _is_accepted(module, number)
                   else "action.ack.requirement", language,
                   card=f"REQ-{int(number):04d}" if number.isdigit() else "the requirement")
    else:
        ack = _say("action.ack.gate" if gate else "action.ack.conversation", language,
                   card=_shown(card))
    _record(project, item.key, "techlead", ack, actor="techlead", offset=10)
    if not card and number.isdigit():
        # A REQUIREMENT'S GATE IS SETTLED WHEN NOTHING IS LEFT OPEN IN ITS DOCUMENT, not when an
        # answer was given: the answer settled the questions it named, and the next one is said
        follow = after_an_answer(project, module, int(number), language=language,
                                 spoken=entry.get("spoken") or {}, by=by)
        return Given(True, ack=f"{ack}\n\n{follow}" if follow else ack)
    _settle(project, item, where="conversation", by=by, answer=text)
    return Given(True, ack=ack)


def _is_accepted(module, number: str) -> bool:
    """Whether requirement `number` is accepted NOW, as the module reads it. A requirement that
    cannot be read is not said to be accepted: the usual line stands."""
    from beeverforge.product.corpus import ACCEPTED

    try:
        req = module.context().corpus.by_number(int(number)) if str(number).isdigit() else None
    except Exception:  # noqa: BLE001 — a double, or a product not readable right now
        log.warning("BEEVERFORGE_REQUIREMENT_STATUS_UNREAD could not read the status of REQ-%s — "
                    "the usual line stands", number, exc_info=True)
        return False
    if req is None:
        log.warning("BEEVERFORGE_REQUIREMENT_STATUS_UNREAD could not read the status of REQ-%s "
                    "(no such requirement) — the usual line stands", number)
        return False
    return getattr(req, "status", "") == ACCEPTED


def _where_settled(item) -> str:
    where = item.about.get("settled_where") or "conversation"
    if where == "forced":
        return "accepted with questions open"
    return f"answered on the {'card' if where == 'card' else 'conversation'}"


def _file_the_documents(module, project, entry: dict, *, by: str) -> list[str]:
    """Every file the person attached to the answer, filed into the product's documents and read
    (`from_chat.file_attachment`): the paths, for the card to cite. A file that could not be filed
    is said in the log and left out — the answer stands without it."""
    from beeverforge.product import attachments as files
    from beeverforge.product import from_chat
    from beeverforge.product.key import product_key

    key, conversation = product_key(project), str(entry.get("thread") or "")
    out: list[str] = []
    for named in entry.get("attachments") or []:
        found = files.find(key, conversation=conversation, ident=str(named.get("id") or ""))
        data = files.data_of(key, found) if found else None
        if found is None or data is None:
            log.warning("BEEVERFORGE_NEEDS_ACTION_FILE_GONE name=%s", named.get("name"))
            continue
        filing = from_chat.file_attachment(module, project, key=key, conversation=conversation,
                                           found=found, data=data, by=by)
        if filing.ok:
            out.append(f"{found.name}: {filing.path}")
        else:
            log.warning("BEEVERFORGE_NEEDS_ACTION_FILE_NOT_FILED name=%s (%s)", found.name,
                        filing.why)
    return out
